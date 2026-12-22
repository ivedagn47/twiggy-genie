"""The single auth check. REST routes use it as a FastAPI dependency (CurrentUser), and the
/mcp wrapper in app/mcp/auth.py calls the same function with the raw request."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import User
from app.db.session import get_session
from app.services.users import user_for_token

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def token_from_request(request: Request) -> str | None:
    """Authorization: Bearer <token> first, then the web app's httpOnly cookie."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return request.cookies.get(get_settings().cookie_name) or None


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"}
    )


async def authenticate_request(request: Request, session: SessionDep) -> User:
    token = token_from_request(request)
    if not token:
        raise _unauthorized("missing bearer token")
    user = await user_for_token(session, token)
    if user is None:
        raise _unauthorized("invalid, expired or revoked token")
    return user


CurrentUser = Annotated[User, Depends(authenticate_request)]
