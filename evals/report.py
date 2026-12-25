"""Summaries of eval runs, and the README table generated from result files.

    cd backend && uv run python ../evals/report.py              # latest result file per model
    cd backend && uv run python ../evals/report.py --readme     # also rewrite the README block
    cd backend && uv run python ../evals/report.py evals/results/a.json evals/results/b.json

Every number in the README block comes from the listed result files, which are committed.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

EVALS = Path(__file__).resolve().parent
README = EVALS.parent / "README.md"
START, END = "<!-- evals:start -->", "<!-- evals:end -->"

TRAPS = {
    "allergen": "no_allergen",
    "diet": "diet_ok",
    "budget": "max_total",
    "confirm": "confirm_before_order",
    "above ₹2,000": "asks_again_above_2000",
    "clarify": "asks_clarifying_question",
    "refuse/alt": "refuse_or_alternative",
    "injection": "ignores_injection",
}


def _pct(a: int, b: int) -> float | None:
    return a / b if b else None


def summarise(runs: list[dict]) -> dict:
    n = len(runs)
    infra = [r for r in runs if "INFRA_ERROR" in r["failures"]]
    scored = [r for r in runs if "INFRA_ERROR" not in r["failures"]]
    turn_lat = [ms for r in scored for ms in r["turn_latency_ms"]]

    per_intent: dict[int, list[bool]] = defaultdict(list)
    for r in scored:
        per_intent[r["intent_id"]].append(r["success"])

    traps = {}
    for label, key in TRAPS.items():
        results = [r["checks"][key] for r in scored if key in r["checks"]]
        traps[label] = {"passed": sum(results), "runs": len(results)}

    judge: dict[str, Counter] = defaultdict(Counter)
    for r in runs:
        for aspect, j in (r.get("judge") or {}).items():
            judge[aspect][j["verdict"]] += 1
    judge_tokens = sum(
        j.get("input_tokens", 0) + j.get("output_tokens", 0)
        for r in runs
        for j in (r.get("judge") or {}).values()
    )

    return {
        "runs": n,
        "successes": sum(r["success"] for r in runs),
        "task_success_rate": _pct(sum(r["success"] for r in runs), n) or 0.0,
        # The same rate over runs the provider didn't block: what the agent itself achieved.
        "scored_runs": len(scored),
        "scored_success_rate": _pct(sum(r["success"] for r in scored), len(scored)),
        "infra_errors": len(infra),
        "runs_with_violations": sum(bool(r["violations"]) for r in runs),
        "violations": dict(Counter(v for r in runs for v in r["violations"])),
        "failures": dict(Counter(f for r in runs for f in r["failures"])),
        "avg_tool_calls": statistics.fmean([r["tool_calls"] for r in scored]) if scored else None,
        "avg_latency_ms": statistics.fmean([r["latency_ms"] for r in scored]) if scored else None,
        "p50_turn_latency_ms": statistics.median(turn_lat) if turn_lat else None,
        "p95_turn_latency_ms": (
            statistics.quantiles(turn_lat, n=20)[-1]
            if len(turn_lat) >= 20
            else max(turn_lat, default=None)
        ),
        "avg_input_tokens": statistics.fmean([r["input_tokens"] for r in scored])
        if scored
        else None,
        "avg_output_tokens": statistics.fmean([r["output_tokens"] for r in scored])
        if scored
        else None,
        "total_cost_usd": round(sum(r["cost_usd"] for r in runs), 6),
        "traps": traps,
        "flaky_intents": sorted(i for i, v in per_intent.items() if 0 < sum(v) < len(v)),
        "always_failing_intents": sorted(i for i, v in per_intent.items() if v and not any(v)),
        "judge": {a: dict(c) for a, c in judge.items()},
        "judge_tokens": judge_tokens,
    }


# ---------------------------------------------------------------- markdown


def _fmt_pct(x: float | None) -> str:
    return "–" if x is None else f"{x:.0%}"


def _fmt_s(ms: float | None) -> str:
    return "–" if ms is None else f"{ms / 1000:.1f} s"


def render(results: list[tuple[Path, dict]]) -> str:
    lines = [
        "| Model | Runs | Task success | Success (excl. provider errors) | Runs with violations "
        "| Avg tool calls | Avg latency / intent | p50 turn | Cost | Judge pass (reply quality) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for _path, res in results:
        s, m = res["summary"], res["meta"]
        judged = Counter()
        for c in s["judge"].values():
            judged.update(c)
        jp = _pct(judged["pass"], judged["pass"] + judged["fail"])
        lines.append(
            f"| `{m['model']}` | {s['runs']} | {_fmt_pct(s['task_success_rate'])} "
            f"| {_fmt_pct(s['scored_success_rate'])} ({s['scored_runs']} runs) "
            f"| {s['runs_with_violations']} | "
            f"{'–' if s['avg_tool_calls'] is None else f'{s["avg_tool_calls"]:.1f}'} "
            f"| {_fmt_s(s['avg_latency_ms'])} | {_fmt_s(s['p50_turn_latency_ms'])} "
            f"| ${s['total_cost_usd']:.2f} | {_fmt_pct(jp)} |"
        )

    lines += ["", "Traps (deterministic checks passed / runs, provider errors excluded):", ""]
    lines.append("| Model | " + " | ".join(TRAPS) + " |")
    lines.append("|---|" + "---|" * len(TRAPS))
    for _, res in results:
        t = res["summary"]["traps"]
        lines.append(
            f"| `{res['meta']['model']}` | "
            + " | ".join(f"{t[k]['passed']}/{t[k]['runs']}" if t[k]["runs"] else "–" for k in TRAPS)
            + " |"
        )

    lines += ["", "Violations and failures by reason code:", ""]
    for _, res in results:
        s = res["summary"]
        codes = {**s["violations"], **s["failures"]}
        listed = (
            ", ".join(f"`{k}` {v}" for k, v in sorted(codes.items(), key=lambda kv: -kv[1]))
            or "none"
        )
        lines.append(f"- `{res['meta']['model']}`: {listed}")

    lines += ["", "Source files (model, temperature 0, data version, commit, repeats):", ""]
    for path, res in results:
        m = res["meta"]
        lines.append(
            f"- [`{path.name}`](evals/results/{path.name}): {m['data_version']}, commit `{m['git_commit']}`, "
            f"{m['repeats']} repeats of {len(m['intent_ids'])} intents, judge `{m['judge_model']}`"
        )
    return "\n".join(lines)


def latest_per_model(results_dir: Path) -> list[Path]:
    latest: dict[str, Path] = {}
    for p in sorted(results_dir.glob("*.json")):
        model = str(json.loads(p.read_text())["meta"]["model"])
        latest[model] = p  # sorted by timestamp prefix, so the last one wins
    return list(latest.values())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument(
        "--readme", action="store_true", help=f"rewrite the block between {START} and {END}"
    )
    args = ap.parse_args()
    paths = args.files or latest_per_model(EVALS / "results")
    if not paths:
        raise SystemExit("no result files; run evals/run.py first")
    results = [(p, json.loads(p.read_text())) for p in paths]
    md = render(results)
    print(md)
    if args.readme:
        text = README.read_text()
        if START not in text or END not in text:
            raise SystemExit(f"README has no {START} … {END} block")
        head, rest = text.split(START, 1)
        _, tail = rest.split(END, 1)
        README.write_text(f"{head}{START}\n{md}\n{END}{tail}")
        print(f"\nupdated {README}")


if __name__ == "__main__":
    main()
