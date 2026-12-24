"""Rule violations raised by services. REST maps them to HTTP errors; MCP tools to tool errors."""

from typing import Any


class DomainError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, /, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details


def not_found(what: str, id_: object) -> DomainError:
    return DomainError(
        f"{what.upper()}_NOT_FOUND", f"{what.replace('_', ' ')} {id_} not found", 404
    )
