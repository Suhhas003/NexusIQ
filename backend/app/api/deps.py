"""Request dependencies: authenticated user, organization scope and permission checks.

Every organization-scoped route depends on `require(Permission.X)`, which:
  1. authenticates the bearer token,
  2. reads the X-Org-Id header,
  3. verifies membership in that organization in the database,
  4. checks the member's role grants the permission.
A user who is not a member receives 404 (the organization's existence is not disclosed).
"""

import uuid
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, forbidden, not_found
from app.core.rbac import Permission, has_permission
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import Membership, Organization, User

DbSession = Annotated[Session, Depends(get_db)]

_bearer = HTTPBearer(auto_error=False)


def _unauthorized(msg: str = "Not authenticated") -> AppError:
    return AppError(401, "unauthorized", msg)


def get_current_user(
    db: DbSession, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> User:
    if creds is None or creds.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        user_id = decode_access_token(creds.credentials)
    except (jwt.PyJWTError, ValueError):
        raise _unauthorized("Invalid or expired token") from None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("Invalid or expired token")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


@dataclass(frozen=True)
class OrgContext:
    user: User
    organization: Organization
    membership: Membership
    trace_id: str

    @property
    def org_id(self) -> uuid.UUID:
        return self.organization.id

    @property
    def role(self) -> str:
        return self.membership.role


def get_org_context(
    request: Request,
    db: DbSession,
    user: CurrentUser,
    x_org_id: Annotated[str | None, Header(alias="X-Org-Id")] = None,
) -> OrgContext:
    if not x_org_id:
        raise AppError(400, "missing_org", "X-Org-Id header is required for organization-scoped endpoints")
    try:
        org_id = uuid.UUID(x_org_id)
    except ValueError:
        raise AppError(400, "invalid_org", "X-Org-Id must be a UUID") from None
    membership = db.scalar(
        select(Membership).where(Membership.organization_id == org_id, Membership.user_id == user.id)
    )
    if membership is None:
        raise not_found("Organization")
    return OrgContext(user=user, organization=membership.organization, membership=membership,
                      trace_id=request.state.trace_id)


def require(permission: Permission):
    def _dep(ctx: Annotated[OrgContext, Depends(get_org_context)]) -> OrgContext:
        if not has_permission(ctx.role, permission):
            raise forbidden(f"Role '{ctx.role}' lacks permission '{permission.value}'")
        return ctx

    return _dep
