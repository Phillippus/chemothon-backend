from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.auth.security import generate_plaintext_token, hash_token
from app.db import get_db
from app.domain.models import ApiToken, User
from app.schemas.auth import CurrentUserOut, TokenIssueRequest, TokenIssueResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/tokens", response_model=TokenIssueResponse, status_code=status.HTTP_201_CREATED)
def issue_token(
    body: TokenIssueRequest,
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Admin-only: issue a new bearer token for a clinician/admin user.
    The very first admin token must be bootstrapped via scripts/issue_token.py
    since no token exists yet to authorize this endpoint."""
    user = db.query(User).filter(User.email == body.email).first()
    if user is None:
        user = User(name=body.name, email=body.email, role=body.role)
        db.add(user)
        db.flush()

    plaintext = generate_plaintext_token()
    db.add(ApiToken(user_id=user.id, token_hash=hash_token(plaintext)))
    db.commit()

    return TokenIssueResponse(user_id=user.id, token=plaintext)


@router.get("/me", response_model=CurrentUserOut)
def whoami(user: User = Depends(get_current_user)):
    return user
