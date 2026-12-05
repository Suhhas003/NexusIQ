from fastapi import APIRouter, Request, status
from sqlalchemy import func, select

from app.services import datamix
from app.api.deps import CurrentUser, DbSession
from app.core.errors import AppError, conflict
from app.core.rbac import Role, permissions_for
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Membership, User
from app.schemas.identity import (
    LoginRequest,
    MeResponse,
    OrgMembershipOut,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.services import audit

router = APIRouter(prefix="/auth", tags=["auth"])

# Used to equalise timing when the email does not exist.
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password-1")


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: DbSession, request: Request) -> User:
    email = body.email.lower()
    if db.scalar(select(func.count()).select_from(User).where(User.email == email)):
        raise conflict("An account with this email already exists")
    user = User(email=email, full_name=body.full_name, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    audit.record(db, action="auth.register", actor_user_id=user.id, target_type="user", target_id=user.id,
                 trace_id=request.state.trace_id)
    db.commit()
    return user


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: DbSession, request: Request) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok or not user.is_active:
        audit.record(db, action="auth.login_failed", details={"email": body.email.lower()},
                     trace_id=request.state.trace_id)
        db.commit()
        raise AppError(401, "invalid_credentials", "Incorrect email or password")
    token, expires_in = create_access_token(user.id)
    audit.record(db, action="auth.login", actor_user_id=user.id, target_type="user", target_id=user.id,
                 trace_id=request.state.trace_id)
    db.commit()
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=MeResponse)
def me(user: CurrentUser, db: DbSession) -> MeResponse:
    rows = db.scalars(select(Membership).where(Membership.user_id == user.id)).all()
    return MeResponse(
        user=UserOut.model_validate(user),
        memberships=[
            OrgMembershipOut(
                organization_id=m.organization_id,
                organization_name=m.organization.name,
                base_currency=m.organization.base_currency,
                data_mix=datamix.data_mix(db, m.organization_id),
                role=Role(m.role),
                permissions=permissions_for(m.role),
            )
            for m in sorted(rows, key=lambda m: m.organization.name.lower())
        ],
    )
