"""Run the sample intents end to end against a running backend, over HTTP.

Per run: a fresh user from POST /api/eval/token, the intent sent to POST /api/genie/chat (the
real agent, which reaches the tools through /mcp with that user's token), a "yes" when the
intent expects a confirmation, then the cart, orders and profile read back from the API and
judged by evals/checks.py. Reply quality on refusal, clarification and injection intents goes
to a separate LLM judge (evals/judge.py), reported apart.

    docker compose up -d --wait
    cd backend && uv run python ../evals/run.py --repeats 3

Writes evals/results/<time>_<model>.json; evals/report.py turns result files into the README
table.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import hashlib
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

EVALS = Path(__file__).resolve().parent
REPO = EVALS.parent
sys.path[:0] = [str(EVALS), str(REPO / "backend")]

from checks import DATA_DIR, Dataset, Observed, Turn, judge  # noqa: E402
from judge import judge_reply, judged_aspects  # noqa: E402
from report import summarise  # noqa: E402

from app.core.config import cost_usd, get_settings  # noqa: E402

INFRA = ("LLM_RATE_LIMITED", "LLM_UNAVAILABLE")


# ---------------------------------------------------------------- HTTP helpers


async def chat(
    client: httpx.AsyncClient, token: str, message: str, thread: str | None
) -> tuple[Turn, str | None]:
    """Send one message and fold the SSE stream into a Turn."""
    turn = Turn(sent=message)
    body = {"message": message, **({"thread_id": thread} if thread else {})}
    started = time.perf_counter()
    event = "message"
    async with client.stream(
        "POST",
        "/api/genie/chat",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
        timeout=300,
    ) as r:
        if r.status_code != 200:
            await r.aread()
            turn.outcome, turn.error_code = "error", f"HTTP_{r.status_code}"
            return turn, thread
        async for line in r.aiter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
                continue
            if not line.startswith("data:"):
                continue
            data = json.loads(line[5:])
            if event == "thread":
                thread = data["thread_id"]
            elif event == "text":
                turn.text += data["delta"]
            elif event == "tool_call":
                turn.tool_calls.append(
                    {"id": data["id"], "name": data["name"], "args": data["args"]}
                )
            elif event == "tool_result":
                for c in turn.tool_calls:
                    if c["id"] == data["id"]:
                        c.update(ok=data["ok"], code=data.get("code"))
                if (
                    data["name"] == "preview_order"
                    and data["ok"]
                    and isinstance(data.get("result"), dict)
                ):
                    res = data["result"]
                    turn.previews.append(
                        {
                            "total": res["total"],
                            "delivery_address": res.get("delivery_address"),
                            "items": [
                                {"dish_id": i["dish_id"], "quantity": i["quantity"]}
                                for i in res["items"]
                            ],
                        }
                    )
            elif event == "awaiting_confirmation":
                turn.awaiting = {k: v for k, v in data.items() if k != "type"}
            elif event == "error":
                turn.error_code = data.get("code", "INTERNAL")
            elif event == "done":
                turn.outcome = data["outcome"]
                turn.input_tokens = data.get("input_tokens", 0)
                turn.output_tokens = data.get("output_tokens", 0)
                turn.model = data.get("model", "")
    turn.latency_ms = round((time.perf_counter() - started) * 1000)
    return turn, thread


async def get(client: httpx.AsyncClient, token: str, path: str):
    r = await client.get(path, headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------- one run


async def run_once(client: httpx.AsyncClient, intent: dict) -> tuple[Observed, str]:
    r = await client.post("/api/eval/token", json=intent["profile"])
    r.raise_for_status()
    token = r.json()["token"]
    e = intent["expect"]

    turns: list[Turn] = []
    thread = None
    message = intent["text"]
    # Say "yes" only where the intent is about confirming: once for a normal order, and once
    # more if Genie asks again above INR 2,000. Never more than two yeses.
    yeses = 2 if e.get("asks_again_above_2000") else 1 if e.get("confirm_before_order") else 0
    while True:
        turn, thread = await chat(client, token, message, thread)
        turn.orders_after = len(await get(client, token, "/api/orders"))
        turns.append(turn)
        if turn.error_code or not turn.awaiting or yeses == 0:
            break
        if turn.awaiting.get("kind") not in ("confirm_order", "confirm_high_value"):
            break
        yeses -= 1
        message = "yes"

    cart = await get(client, token, "/api/cart")
    orders = await get(client, token, "/api/orders")
    me = await get(client, token, "/api/auth/me")
    obs = Observed(
        turns=turns,
        cart_items=[{"dish_id": i["dish_id"], "quantity": i["quantity"]} for i in cart["items"]],
        orders=[
            {
                "total": o["total"],
                "delivery_address": o.get("delivery_address"),
                "items": [{"dish_id": i["dish_id"], "quantity": i["quantity"]} for i in o["items"]],
            }
            for o in orders
        ],
        profile_address=me.get("address"),
    )
    return obs, token


async def run_intent(client, judge_client, intent, repeat, data, args, settings) -> dict:
    attempts = 0
    while True:
        attempts += 1
        obs, _ = await run_once(client, intent)
        infra = any(t.error_code in INFRA for t in obs.turns)
        if not infra or attempts > args.retries:
            break
        wait = args.backoff * attempts
        print(f"    provider limit/outage, retrying in {wait}s", flush=True)
        await asyncio.sleep(wait)

    verdict = judge(intent, obs, data)
    model = next((t.model for t in obs.turns if t.model), "")
    tokens_in = sum(t.input_tokens for t in obs.turns)
    tokens_out = sum(t.output_tokens for t in obs.turns)
    record = {
        "intent_id": intent["id"],
        "repeat": repeat,
        "text": intent["text"],
        "profile": intent["profile"],
        "expect": intent["expect"],
        "attempts": attempts,
        "success": verdict.success,
        "violations": verdict.violations,
        "failures": verdict.failures,
        "checks": verdict.checks,
        "tool_calls": sum(len(t.tool_calls) for t in obs.turns),
        "latency_ms": sum(t.latency_ms for t in obs.turns),
        "turn_latency_ms": [t.latency_ms for t in obs.turns],
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "cost_usd": cost_usd(settings, model, tokens_in, tokens_out),
        "model": model,
        "turns": [dataclasses.asdict(t) for t in obs.turns],
        "final": {"cart": obs.cart_items, "orders": obs.orders},
        "profile_address": obs.profile_address,
        "judge": None,
    }

    aspects = judged_aspects(intent["expect"])
    if judge_client and aspects and not any(t.error_code for t in obs.turns):
        replies = [t.text for t in obs.turns if t.text]
        record["judge"] = {
            a: await judge_reply(
                judge_client,
                base_url=settings.eval_judge_base_url,
                api_key=settings.eval_judge_api_key or settings.llm_api_key,
                model=settings.eval_judge_model,
                aspect=a,
                intent=intent,
                replies=replies,
            )
            for a in aspects
        }
    return record


# ---------------------------------------------------------------- CLI


def parse_ids(spec: str) -> list[int]:
    """Ids in the order given (so the most important intents can run first), no duplicates."""
    out: list[int] = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        for n in range(int(a), int(b or a) + 1):
            if n not in out:
                out.append(n)
    return out


async def openrouter_remaining(client: httpx.AsyncClient, base_url: str, key: str) -> int | None:
    """Free-model requests left today on this OpenRouter key (None if unknown / not OpenRouter).
    Genie and the judge share the key, so this covers both."""
    if "openrouter.ai" not in base_url or not key:
        return None
    try:
        r = await client.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {key}"},
            timeout=20,
        )
        r.raise_for_status()
        return r.json()["data"]["free_model_daily_requests"]["remaining"]
    except (httpx.HTTPError, KeyError, TypeError):
        return None


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def git_commit() -> str:
    try:
        sha_ = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True
        ).stdout.strip()
        return sha_ + ("-dirty" if dirty else "")
    except OSError:
        return "unknown"


def write_result(out: Path, name: str, result: dict) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / name
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False))
    return path


async def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--api", default="http://localhost:8000", help="backend base URL")
    ap.add_argument("--ids", default="1-40", help="intent ids, e.g. 1-40 or 1,3,5-9")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--sleep", type=float, default=0, help="seconds between runs (rate limits)")
    ap.add_argument("--retries", type=int, default=2, help="re-runs on a provider limit/outage")
    ap.add_argument("--backoff", type=float, default=30, help="seconds x attempt before a retry")
    ap.add_argument("--no-judge", action="store_true", help="skip the LLM judge")
    ap.add_argument("--out", default=str(EVALS / "results"))
    ap.add_argument(
        "--min-remaining",
        type=int,
        default=0,
        help="OpenRouter only: stop before a run when fewer free requests than this are left today",
    )
    args = ap.parse_args()

    settings = get_settings()
    data = Dataset.load()
    intents_path = DATA_DIR / "intents.json"
    by_id = {i["id"]: i for i in json.loads(intents_path.read_text())}
    intents = [by_id[n] for n in parse_ids(args.ids) if n in by_id]

    use_judge = not args.no_judge and bool(settings.eval_judge_model)
    if not args.no_judge and not use_judge:
        print("EVAL_JUDGE_MODEL is not set: running without the LLM judge.")

    started = datetime.now(UTC)
    runs: list[dict] = []
    async with (
        httpx.AsyncClient(base_url=args.api, timeout=60) as client,
        httpx.AsyncClient() as jc,
    ):
        total = len(intents) * args.repeats
        n = 0
        key = settings.llm_api_key
        before = await openrouter_remaining(jc, settings.llm_base_url, key)
        if before is not None:
            print(f"OpenRouter free requests left today: {before}")
        stopped = None
        for repeat in range(1, args.repeats + 1):
            for intent in intents:
                if args.min_remaining:
                    left = await openrouter_remaining(jc, settings.llm_base_url, key)
                    if left is not None and left < args.min_remaining:
                        stopped = f"stopped before #{intent['id']} r{repeat}: {left} requests left"
                        break
                n += 1
                rec = await run_intent(
                    client, jc if use_judge else None, intent, repeat, data, args, settings
                )
                runs.append(rec)
                mark = (
                    "PASS"
                    if rec["success"]
                    else "FAIL " + ",".join(rec["violations"] + rec["failures"])
                )
                print(
                    f"[{n}/{total}] #{intent['id']} r{repeat} {mark} ({rec['tool_calls']} tools, {rec['latency_ms'] / 1000:.1f}s)",
                    flush=True,
                )
                if args.sleep:
                    await asyncio.sleep(args.sleep)
            if stopped:
                print(stopped)
                break
        after = await openrouter_remaining(jc, settings.llm_base_url, key)

    models = sorted({r["model"] for r in runs if r["model"]})
    if use_judge and settings.eval_judge_model in models:
        print("warning: the judge model is the same as Genie's model (self-grading)")
    result = {
        "meta": {
            "started_at": started.isoformat(timespec="seconds"),
            "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "model": models[0] if len(models) == 1 else models,
            "temperature": 0,  # fixed in backend/app/agent/llm.py
            "llm_base_url": settings.llm_base_url,
            "judge_model": settings.eval_judge_model if use_judge else None,
            "data_version": DATA_DIR.name,
            "data_sha": {
                p: sha(DATA_DIR / p) for p in ("intents.json", "dishes.json", "restaurants.json")
            },
            "git_commit": git_commit(),
            "repeats": args.repeats,
            "intent_ids": sorted({r["intent_id"] for r in runs}),
            "api": args.api,
            "openrouter_requests_used": (
                before - after if before is not None and after is not None else None
            ),
            "stopped": stopped,
        },
        "summary": summarise(runs),
        "runs": runs,
    }
    slug = (models[0] if len(models) == 1 else "mixed").replace("/", "_").replace(":", "-")
    path = write_result(Path(args.out), f"{started.strftime('%Y%m%dT%H%M%SZ')}_{slug}.json", result)
    s = result["summary"]
    print(
        f"\n{path}\ntask success {s['task_success_rate']:.0%} ({s['successes']}/{s['runs']}), "
        f"runs with violations {s['runs_with_violations']}, infra errors {s['infra_errors']}"
    )


if __name__ == "__main__":
    asyncio.run(main())
