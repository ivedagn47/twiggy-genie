from fastapi import APIRouter, HTTPException, status

from app.api.deps import SessionDep
from app.core.config import get_settings
from app.schemas.auth import EvalTokenIn, EvalTokenOut
from app.services.users import create_user, issue_token

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token")
async def eval_token(body: EvalTokenIn, session: SessionDep) -> EvalTokenOut:
    """Create a fresh user with this profile and return a bearer token for the API and /mcp."""
    if not get_settings().enable_eval_token:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    user = await create_user(session, body)
    token = await issue_token(session, user)
    await session.commit()
    return EvalTokenOut(token=token)
