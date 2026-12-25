"""Re-judge stored runs with the current evals/checks.py, without calling the agent again.

    cd backend && uv run python ../evals/rescore.py ../evals/results/<file>.json

Each run keeps the full observation (turns, tool trace, previews, final cart and orders), so a
checker fix can be applied to old results. The file records when and with which commit it was
re-scored; the agent's behaviour in it is unchanged.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

EVALS = Path(__file__).resolve().parent
sys.path.insert(0, str(EVALS))

from checks import Dataset, Observed, Turn, judge  # noqa: E402
from report import summarise  # noqa: E402
from run import git_commit  # noqa: E402


def observed(rec: dict) -> Observed:
    return Observed(
        turns=[Turn(**t) for t in rec["turns"]],
        cart_items=rec["final"]["cart"],
        orders=rec["final"]["orders"],
        # Older files lack it; eval-token users never have an address, so None is exact.
        profile_address=rec.get("profile_address"),
    )


def rescore(path: Path, data: Dataset) -> dict:
    result = json.loads(path.read_text())
    for rec in result["runs"]:
        intent = {k: rec[k] for k in ("text", "profile", "expect")} | {"id": rec["intent_id"]}
        v = judge(intent, observed(rec), data)
        rec.update(success=v.success, violations=v.violations, failures=v.failures, checks=v.checks)
    result["summary"] = summarise(result["runs"])
    result["meta"]["rescored"] = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": git_commit(),
    }
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False))
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", type=Path)
    data = Dataset.load()
    for p in ap.parse_args().files:
        s = rescore(p, data)["summary"]
        print(f"{p.name}: {s['successes']}/{s['runs']} succeed, failures {s['failures']}")


if __name__ == "__main__":
    main()
