from fastapi import APIRouter, HTTPException, Request, Response, status

from app.api.deps import CurrentUser, SessionDep, token_from_request
from app.core.config import get_settings
from app.schemas.auth import AuthOut, LoginIn, ProfileUpdateIn, SignupIn, UserOut
from app.services.users import (
    CITY_CENTRES,
    EmailTakenError,
    authenticate_password,
    create_user,
    issue_token,
    revoke_token,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        s.cookie_name,
        token,
        max_age=s.access_token_ttl_minutes * 60,
        httponly=True,
        secure=s.cookie_secure,
        samesite=s.cookie_samesite,  # type: ignore[arg-type]
        path="/",
    )


@router.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(body: SignupIn, response: Response, session: SessionDep) -> AuthOut:
    try:
        user = await create_user(
            session,
            body,
            email=body.email,
            password=body.password,
            name=body.name,
            address=body.address,
            lat=body.lat,
            lng=body.lng,
        )
    except EmailTakenError:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered") from None
    token = await issue_token(session, user)
    await session.commit()
    _set_cookie(response, token)
    return AuthOut(token=token, user=UserOut.model_validate(user))


@router.post("/login")
async def login(body: LoginIn, response: Response, session: SessionDep) -> AuthOut:
    user = await authenticate_password(session, body.email, body.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    token = await issue_token(session, user)
    await session.commit()
    _set_cookie(response, token)
    return AuthOut(token=token, user=UserOut.model_validate(user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, session: SessionDep) -> None:
    """Revokes the presented token. Idempotent: an unknown or already revoked token is fine."""
    token = token_from_request(request)
    if token:
        await revoke_token(session, token)
        await session.commit()
    s = get_settings()
    response.delete_cookie(
        s.cookie_name,
        path="/",
        httponly=True,
        secure=s.cookie_secure,
        samesite=s.cookie_samesite,  # type: ignore[arg-type]
    )


@router.get("/me")
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me")
async def update_me(body: ProfileUpdateIn, user: CurrentUser, session: SessionDep) -> UserOut:
    """Update the profile; only fields sent change. A new city without coordinates moves the
    delivery location to that city's centre. Diet and allergen changes apply to the next cart
    action and preview."""
    changes = {
        k: v
        for k, v in body.model_dump(exclude_unset=True).items()
        if v is not None or k in ("name", "address", "budget")
    }
    for field, value in changes.items():
        setattr(user, field, value)
    if "city" in changes and not {"lat", "lng"} & changes.keys():
        user.lat, user.lng = CITY_CENTRES[user.city]
    await session.commit()
    return UserOut.model_validate(user)
