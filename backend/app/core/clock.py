"""The one source of "now" for commerce rules. Tests replace `now` to move time forward."""

from datetime import UTC, datetime


def now() -> datetime:
    return datetime.now(UTC)
