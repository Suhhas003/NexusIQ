"""Role-based access control.

Roles come from the project documentation ([DOC] §9.1): Admin, Owner/CEO, Finance Manager,
Operations Manager and Analyst. Permissions are checked in backend dependencies, never only in the UI.

Design choice (documented in docs/IMPLEMENTATION_PLAN.md): the Admin role administers the workspace
(users, mappings, settings) but is *not* a business approval authority; decision approval belongs to
Owner, Finance Manager and Operations Manager.
"""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OWNER = "owner"
    FINANCE_MANAGER = "finance_manager"
    OPERATIONS_MANAGER = "operations_manager"
    ANALYST = "analyst"


class Permission(StrEnum):
    ORG_READ = "org:read"
    ORG_MANAGE_MEMBERS = "org:manage_members"
    SETTINGS_MANAGE = "settings:manage"
    DATA_READ = "data:read"
    DATA_UPLOAD = "data:upload"
    FINANCE_READ = "finance:read"
    FINANCE_RECONCILE = "finance:reconcile"
    DECISION_READ = "decision:read"
    DECISION_CREATE = "decision:create"
    DECISION_APPROVE = "decision:approve"
    PLAN_RUN = "plan:run"
    REPORT_EXPORT = "report:export"
    AUDIT_READ = "audit:read"


_P = Permission

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(
        {_P.ORG_READ, _P.ORG_MANAGE_MEMBERS, _P.SETTINGS_MANAGE, _P.DATA_READ, _P.DATA_UPLOAD,
         _P.FINANCE_READ, _P.DECISION_READ, _P.REPORT_EXPORT, _P.AUDIT_READ}
    ),
    Role.OWNER: frozenset(Permission),
    Role.FINANCE_MANAGER: frozenset(
        {_P.ORG_READ, _P.DATA_READ, _P.DATA_UPLOAD, _P.FINANCE_READ, _P.FINANCE_RECONCILE,
         _P.DECISION_READ, _P.DECISION_CREATE, _P.DECISION_APPROVE, _P.PLAN_RUN, _P.REPORT_EXPORT, _P.AUDIT_READ}
    ),
    Role.OPERATIONS_MANAGER: frozenset(
        {_P.ORG_READ, _P.DATA_READ, _P.DATA_UPLOAD, _P.FINANCE_READ, _P.DECISION_READ,
         _P.DECISION_CREATE, _P.DECISION_APPROVE, _P.PLAN_RUN, _P.REPORT_EXPORT}
    ),
    Role.ANALYST: frozenset(
        {_P.ORG_READ, _P.DATA_READ, _P.DATA_UPLOAD, _P.FINANCE_READ, _P.DECISION_READ,
         _P.DECISION_CREATE, _P.PLAN_RUN, _P.REPORT_EXPORT}
    ),
}


def has_permission(role: str, permission: Permission) -> bool:
    try:
        return permission in ROLE_PERMISSIONS[Role(role)]
    except ValueError:
        return False


def permissions_for(role: str) -> list[str]:
    try:
        return sorted(p.value for p in ROLE_PERMISSIONS[Role(role)])
    except ValueError:
        return []
