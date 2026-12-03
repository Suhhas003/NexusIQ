import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, OrgContext, require
from app.core.errors import AppError, conflict, not_found
from app.core.rbac import Permission, Role
from app.models import Membership, Organization, User
from app.schemas.identity import (
    MemberAdd,
    MemberOut,
    MemberRoleUpdate,
    OrganizationCreate,
    OrganizationOut,
    OrganizationUpdate,
)
from app.services import audit

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.post("", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
def create_organization(body: OrganizationCreate, user: CurrentUser, db: DbSession, request: Request) -> Organization:
    org = Organization(**body.model_dump())
    db.add(org)
    db.flush()
    db.add(Membership(organization_id=org.id, user_id=user.id, role=Role.OWNER.value))
    audit.record(db, action="org.create", organization_id=org.id, actor_user_id=user.id,
                 target_type="organization", target_id=org.id, details={"name": org.name},
                 trace_id=request.state.trace_id)
    db.commit()
    return org


@router.get("", response_model=list[OrganizationOut])
def list_my_organizations(user: CurrentUser, db: DbSession) -> list[Organization]:
    stmt = (
        select(Organization)
        .join(Membership, Membership.organization_id == Organization.id)
        .where(Membership.user_id == user.id)
        .order_by(Organization.name)
    )
    return list(db.scalars(stmt).all())


def _check_path_matches_header(org_id: uuid.UUID, ctx: OrgContext) -> None:
    if org_id != ctx.org_id:
        raise AppError(400, "org_mismatch", "Path organization id must match the X-Org-Id header")


@router.get("/{org_id}", response_model=OrganizationOut)
def get_organization(org_id: uuid.UUID, ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))]):
    _check_path_matches_header(org_id, ctx)
    return ctx.organization


@router.patch("/{org_id}", response_model=OrganizationOut)
def update_organization(
    org_id: uuid.UUID,
    body: OrganizationUpdate,
    db: DbSession,
    ctx: Annotated[OrgContext, Depends(require(Permission.SETTINGS_MANAGE))],
):
    _check_path_matches_header(org_id, ctx)
    changes = body.model_dump(exclude_none=True)
    org = db.get(Organization, ctx.org_id)
    for k, v in changes.items():
        setattr(org, k, v)
    audit.record(db, action="org.update", organization_id=org.id, actor_user_id=ctx.user.id,
                 target_type="organization", target_id=org.id, details=changes, trace_id=ctx.trace_id)
    db.commit()
    return org


@router.get("/{org_id}/members", response_model=list[MemberOut])
def list_members(org_id: uuid.UUID, db: DbSession, ctx: Annotated[OrgContext, Depends(require(Permission.ORG_READ))]):
    _check_path_matches_header(org_id, ctx)
    rows = db.execute(
        select(Membership, User).join(User, User.id == Membership.user_id).where(Membership.organization_id == ctx.org_id)
        .order_by(User.full_name)
    ).all()
    return [MemberOut(user_id=u.id, email=u.email, full_name=u.full_name, role=Role(m.role), joined_at=m.created_at)
            for m, u in rows]


@router.post("/{org_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def add_member(
    org_id: uuid.UUID,
    body: MemberAdd,
    db: DbSession,
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_MANAGE_MEMBERS))],
):
    _check_path_matches_header(org_id, ctx)
    _guard_owner_grant(ctx, body.role)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        raise AppError(404, "user_not_found", "No registered user with this email; ask them to register first")
    if db.scalar(select(Membership).where(Membership.organization_id == ctx.org_id, Membership.user_id == user.id)):
        raise conflict("User is already a member of this organization")
    m = Membership(organization_id=ctx.org_id, user_id=user.id, role=body.role.value)
    db.add(m)
    audit.record(db, action="org.member_add", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="user", target_id=user.id, details={"role": body.role.value}, trace_id=ctx.trace_id)
    db.commit()
    return MemberOut(user_id=user.id, email=user.email, full_name=user.full_name, role=body.role, joined_at=m.created_at)


@router.patch("/{org_id}/members/{user_id}", response_model=MemberOut)
def change_member_role(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    body: MemberRoleUpdate,
    db: DbSession,
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_MANAGE_MEMBERS))],
):
    _check_path_matches_header(org_id, ctx)
    m = _get_member(db, ctx.org_id, user_id)
    _guard_owner_grant(ctx, body.role)
    if m.role == Role.OWNER.value and body.role != Role.OWNER:
        _guard_not_last_owner(db, ctx.org_id)
        if ctx.role != Role.OWNER.value:
            raise AppError(403, "forbidden", "Only an owner can change another owner's role")
    old = m.role
    m.role = body.role.value
    audit.record(db, action="org.member_role_change", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="user", target_id=user_id, details={"from": old, "to": body.role.value},
                 trace_id=ctx.trace_id)
    db.commit()
    return MemberOut(user_id=m.user.id, email=m.user.email, full_name=m.user.full_name, role=body.role,
                     joined_at=m.created_at)


@router.delete("/{org_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    db: DbSession,
    ctx: Annotated[OrgContext, Depends(require(Permission.ORG_MANAGE_MEMBERS))],
):
    _check_path_matches_header(org_id, ctx)
    m = _get_member(db, ctx.org_id, user_id)
    if m.role == Role.OWNER.value:
        if ctx.role != Role.OWNER.value:
            raise AppError(403, "forbidden", "Only an owner can remove an owner")
        _guard_not_last_owner(db, ctx.org_id)
    db.delete(m)
    audit.record(db, action="org.member_remove", organization_id=ctx.org_id, actor_user_id=ctx.user.id,
                 target_type="user", target_id=user_id, trace_id=ctx.trace_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _get_member(db, org_id: uuid.UUID, user_id: uuid.UUID) -> Membership:
    m = db.scalar(select(Membership).where(Membership.organization_id == org_id, Membership.user_id == user_id))
    if m is None:
        raise not_found("Member")
    return m


def _guard_owner_grant(ctx: OrgContext, role: Role) -> None:
    if role == Role.OWNER and ctx.role != Role.OWNER.value:
        raise AppError(403, "forbidden", "Only an owner can grant the owner role")


def _guard_not_last_owner(db, org_id: uuid.UUID) -> None:
    owners = db.scalar(
        select(func.count()).select_from(Membership)
        .where(Membership.organization_id == org_id, Membership.role == Role.OWNER.value)
    )
    if owners <= 1:
        raise conflict("An organization must keep at least one owner")
