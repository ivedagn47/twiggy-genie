"""FastAPI entry point. Routers (app/api), the MCP mount at /mcp (app/mcp) and the
Genie SSE endpoint (app/agent) are not implemented yet."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings

app = FastAPI(title="Twiggy API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
