"""Password hashing (pwdlib, Argon2) and opaque bearer tokens."""

import hashlib
import secrets

import anyio
from pwdlib import PasswordHash

_hasher = PasswordHash.recommended()
# Verified against when the email is unknown, so login takes the same time either way.
_DUMMY_HASH = _hasher.hash("dummy-password-for-timing")

TOKEN_PREFIX = "tg_"


async def hash_password(password: str) -> str:
    # Argon2 is deliberately slow: keep it off the event loop.
    return await anyio.to_thread.run_sync(_hasher.hash, password)


async def verify_password(password: str, password_hash: str | None) -> bool:
    return (
        await anyio.to_thread.run_sync(_hasher.verify, password, password_hash or _DUMMY_HASH)
        and password_hash is not None
    )


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
