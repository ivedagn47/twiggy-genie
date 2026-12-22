"""User creation and token lifecycle. REST routes, the eval endpoint and /mcp all go through here."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password, hash_token, new_token, verify_password
from app.db.models import AuthToken, User
from app.schemas.auth import ProfileIn

# Default delivery location per city until the user gives an address with coordinates.
CITY_CENTRES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}


class EmailTakenError(Exception):
    pass


async def create_user(
    session: AsyncSession,
    profile: ProfileIn,
    *,
    email: str | None = None,
    password: str | None = None,
    name: str | None = None,
    address: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
) -> User:
    if email is not None:
        email = email.lower()
        taken = await session.scalar(select(User.id).where(func.lower(User.email) == email))
        if taken:
            raise EmailTakenError
    if lat is None or lng is None:
        lat, lng = CITY_CENTRES[profile.city]
    user = User(
        email=email,
        password_hash=await hash_password(password) if password else None,
        name=name,
        address=address,
        city=profile.city,
        lat=lat,
        lng=lng,
        diet=profile.diet,
        allergens=profile.allergens,
        budget=profile.budget,
    )
    session.add(user)
    await session.flush()
    return user


async def authenticate_password(session: AsyncSession, email: str, password: str) -> User | None:
    user = await session.scalar(select(User).where(func.lower(User.email) == email.lower()))
    ok = await verify_password(password, user.password_hash if user else None)
    return user if ok else None


async def issue_token(session: AsyncSession, user: User) -> str:
    token = new_token()
    ttl = timedelta(minutes=get_settings().access_token_ttl_minutes)
    session.add(
        AuthToken(token_hash=hash_token(token), user_id=user.id, expires_at=datetime.now(UTC) + ttl)
    )
    await session.flush()
    return token


async def user_for_token(session: AsyncSession, token: str) -> User | None:
    """The user a token belongs to, or None if it is unknown, expired or revoked."""
    return await session.scalar(
        select(User)
        .join(AuthToken, AuthToken.user_id == User.id)
        .where(
            AuthToken.token_hash == hash_token(token),
            AuthToken.revoked_at.is_(None),
            AuthToken.expires_at > func.now(),
        )
    )


async def revoke_token(session: AsyncSession, token: str) -> None:
    await session.execute(
        update(AuthToken)
        .where(AuthToken.token_hash == hash_token(token), AuthToken.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )
