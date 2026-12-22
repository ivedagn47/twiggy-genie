"""Bearer auth for /mcp, using the same check as the REST routes (app.api.deps)."""

import uuid

from fastapi import HTTPException
from mcp.server.mcpserver import Context
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.deps import authenticate_request
from app.db.session import SessionLocal


class RequireUser:
    """ASGI wrapper: rejects unauthenticated requests to the MCP app with 401, otherwise
    puts the user id on request.state so tools can read it via current_user_id(ctx)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].rstrip("/") != "/mcp":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        try:
            async with SessionLocal() as session:
                user = await authenticate_request(request, session)
        except HTTPException as e:
            response = JSONResponse({"detail": e.detail}, e.status_code, headers=e.headers)
            await response(scope, receive, send)
            return
        scope.setdefault("state", {})["user_id"] = user.id
        await self.app(scope, receive, send)


def current_user_id(ctx: Context) -> uuid.UUID:
    """The authenticated user for an MCP tool call. Tools must take the user from here,
    never from tool arguments."""
    request = ctx.request_context.request
    user_id = getattr(getattr(request, "state", None), "user_id", None)
    if user_id is None:
        raise PermissionError("unauthenticated MCP request")
    return user_id
