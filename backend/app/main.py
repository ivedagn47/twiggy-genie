from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mcp.server.transport_security import TransportSecuritySettings

from app.api import auth, cart, eval, orders, restaurants
from app.core.config import get_settings
from app.db.session import engine
from app.mcp.auth import RequireUser
from app.mcp.server import mcp
from app.services.errors import DomainError

settings = get_settings()

# Built before the lifespan runs so the session manager exists at startup.
mcp_app = mcp.streamable_http_app(
    streamable_http_path="/mcp",
    stateless_http=True,  # no server-side MCP sessions: survives restarts and multiple instances
    transport_security=TransportSecuritySettings(
        allowed_hosts=settings.mcp_allowed_hosts,
        # Requests without an Origin (MCP clients) pass; browser origins must be the web app's.
        allowed_origins=settings.cors_origins,
    ),
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with mcp.session_manager.run():
        yield
    await engine.dispose()


app = FastAPI(title="Twiggy API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
for router in (auth.router, eval.router, restaurants.router, cart.router, orders.router):
    app.include_router(router)


@app.exception_handler(DomainError)
async def domain_error(_: Request, e: DomainError) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": e.code, "message": e.message, "details": e.details}}, e.status
    )


# Mounted last at the root, so FastAPI routes match first and the MCP endpoint is exactly /mcp.
app.mount("/", RequireUser(mcp_app))
