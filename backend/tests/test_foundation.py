"""Phase 1: health, auth, organization workspace, RBAC, tenant isolation, audit trail, migrations."""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.core.rbac import Permission, Role, has_permission
from app.db.base import Base
from tests.conftest import PASSWORD, create_org, org_headers, register_and_login


# ---------- health & migrations ----------

def test_health_reports_database(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"]["ok"] is True
    assert "X-Trace-Id" in r.headers


def test_migrations_match_models(engine):
    """Alembic migrations must produce exactly the schema the ORM models declare."""
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"Migrations out of sync with models: {diff}"


# ---------- auth ----------

def test_register_login_me(client):
    u = register_and_login(client, email="Owner@Example.com", name="Asha Owner")
    r = client.get("/api/v1/auth/me", headers=u["headers"])
    assert r.status_code == 200
    me = r.json()
    assert me["user"]["email"] == "owner@example.com"  # normalised
    assert me["memberships"] == []
    assert "password_hash" not in me["user"]


def test_duplicate_registration_conflicts(client):
    register_and_login(client, email="dup@example.com")
    r = client.post("/api/v1/auth/register", json={"email": "DUP@example.com", "full_name": "X", "password": PASSWORD})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


def test_weak_password_rejected_with_structured_error(client):
    r = client.post("/api/v1/auth/register", json={"email": "w@example.com", "full_name": "W", "password": "short"})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error" and err["trace_id"]
    r = client.post("/api/v1/auth/register",
                    json={"email": "w@example.com", "full_name": "W", "password": "onlyletterspassword"})
    assert r.status_code == 422


def test_wrong_password_and_bad_token(client):
    register_and_login(client, email="a@example.com")
    r = client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "Wrong-passw0rd"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"
    r = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "Wrong-passw0rd"})
    assert r.status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401


# ---------- organizations ----------

def test_creator_becomes_owner(client):
    u = register_and_login(client)
    org_id = create_org(client, u)
    me = client.get("/api/v1/auth/me", headers=u["headers"]).json()
    assert me["memberships"][0]["organization_id"] == org_id
    assert me["memberships"][0]["role"] == "owner"
    assert "decision:approve" in me["memberships"][0]["permissions"]
    r = client.get(f"/api/v1/organizations/{org_id}", headers=org_headers(u, org_id))
    assert r.status_code == 200 and r.json()["base_currency"] == "INR"


def test_org_scope_requires_header(client):
    u = register_and_login(client)
    org_id = create_org(client, u)
    r = client.get(f"/api/v1/organizations/{org_id}/members", headers=u["headers"])
    assert r.status_code == 400 and r.json()["error"]["code"] == "missing_org"


def test_tenant_isolation(client):
    """A user can never read another organization's data, even with its id."""
    alice = register_and_login(client, email="alice@example.com")
    bob = register_and_login(client, email="bob@example.com")
    org_a = create_org(client, alice, "Alice Wholesale")
    org_b = create_org(client, bob, "Bob Retail")

    # Bob sends Alice's org id in the header -> not found (existence not disclosed)
    r = client.get(f"/api/v1/organizations/{org_a}", headers=org_headers(bob, org_a))
    assert r.status_code == 404
    r = client.get("/api/v1/audit-logs", headers=org_headers(bob, org_a))
    assert r.status_code == 404
    # Bob uses his own header but Alice's path id -> rejected
    r = client.get(f"/api/v1/organizations/{org_a}/members", headers=org_headers(bob, org_b))
    assert r.status_code == 400
    # Listing shows only own orgs
    names = [o["name"] for o in client.get("/api/v1/organizations", headers=bob["headers"]).json()]
    assert names == ["Bob Retail"]
    # Audit logs are org-scoped
    logs = client.get("/api/v1/audit-logs", headers=org_headers(bob, org_b)).json()
    assert all(i["action"] != "org.create" or i["details"]["name"] == "Bob Retail" for i in logs["items"])


# ---------- RBAC ----------

def test_role_permission_matrix():
    assert has_permission("owner", Permission.DECISION_APPROVE)
    assert has_permission("finance_manager", Permission.FINANCE_RECONCILE)
    assert not has_permission("analyst", Permission.DECISION_APPROVE)
    assert not has_permission("operations_manager", Permission.FINANCE_RECONCILE)
    assert not has_permission("admin", Permission.DECISION_APPROVE)  # admin is not an approval authority
    assert has_permission("admin", Permission.ORG_MANAGE_MEMBERS)
    assert not has_permission("unknown-role", Permission.ORG_READ)
    assert set(r.value for r in Role) == {"admin", "owner", "finance_manager", "operations_manager", "analyst"}


def test_member_management_and_rbac_enforcement(client):
    owner = register_and_login(client, email="owner@example.com")
    analyst = register_and_login(client, email="analyst@example.com")
    admin = register_and_login(client, email="admin@example.com")
    org = create_org(client, owner)
    h = org_headers(owner, org)

    assert client.post(f"/api/v1/organizations/{org}/members", json={"email": "analyst@example.com", "role": "analyst"},
                       headers=h).status_code == 201
    assert client.post(f"/api/v1/organizations/{org}/members", json={"email": "admin@example.com", "role": "admin"},
                       headers=h).status_code == 201
    # duplicate / unknown user
    assert client.post(f"/api/v1/organizations/{org}/members", json={"email": "analyst@example.com", "role": "analyst"},
                       headers=h).status_code == 409
    assert client.post(f"/api/v1/organizations/{org}/members", json={"email": "ghost@example.com", "role": "analyst"},
                       headers=h).status_code == 404

    # analyst cannot manage members or read audit logs
    ha = org_headers(analyst, org)
    r = client.post(f"/api/v1/organizations/{org}/members", json={"email": "admin@example.com", "role": "owner"},
                    headers=ha)
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    assert client.get("/api/v1/audit-logs", headers=ha).status_code == 403
    assert client.get(f"/api/v1/organizations/{org}/members", headers=ha).status_code == 200

    # admin can manage members but cannot grant owner
    hd = org_headers(admin, org)
    analyst_id = next(m["user_id"] for m in client.get(f"/api/v1/organizations/{org}/members", headers=hd).json()
                      if m["email"] == "analyst@example.com")
    assert client.patch(f"/api/v1/organizations/{org}/members/{analyst_id}", json={"role": "owner"},
                        headers=hd).status_code == 403
    assert client.patch(f"/api/v1/organizations/{org}/members/{analyst_id}", json={"role": "finance_manager"},
                        headers=hd).status_code == 200

    # last owner cannot be removed or demoted
    owner_id = client.get("/api/v1/auth/me", headers=owner["headers"]).json()["user"]["id"]
    assert client.delete(f"/api/v1/organizations/{org}/members/{owner_id}", headers=h).status_code == 409
    assert client.patch(f"/api/v1/organizations/{org}/members/{owner_id}", json={"role": "analyst"},
                        headers=h).status_code == 409

    assert client.delete(f"/api/v1/organizations/{org}/members/{analyst_id}", headers=h).status_code == 204
    assert client.get(f"/api/v1/organizations/{org}", headers=ha).status_code == 404  # access revoked


def test_settings_update_requires_permission(client):
    owner = register_and_login(client)
    org = create_org(client, owner)
    r = client.patch(f"/api/v1/organizations/{org}", json={"base_currency": "usd"}, headers=org_headers(owner, org))
    assert r.status_code == 422  # currency must be ISO-4217 upper-case
    r = client.patch(f"/api/v1/organizations/{org}", json={"base_currency": "USD"}, headers=org_headers(owner, org))
    assert r.status_code == 200 and r.json()["base_currency"] == "USD"


# ---------- audit ----------

def test_audit_trail_records_actions(client):
    owner = register_and_login(client)
    org = create_org(client, owner)
    client.patch(f"/api/v1/organizations/{org}", json={"name": "ABC Retail Renamed"}, headers=org_headers(owner, org))
    r = client.get("/api/v1/audit-logs?limit=10", headers=org_headers(owner, org))
    assert r.status_code == 200
    page = r.json()
    actions = [i["action"] for i in page["items"]]
    assert "org.create" in actions and "org.update" in actions
    assert page["total"] == len(page["items"]) and page["limit"] == 10
    r = client.get("/api/v1/audit-logs?action=org.update", headers=org_headers(owner, org))
    assert [i["action"] for i in r.json()["items"]] == ["org.update"]
    assert client.get("/api/v1/audit-logs?limit=1000", headers=org_headers(owner, org)).status_code == 422


def test_hosted_postgres_urls_use_psycopg_driver():
    from app.core.config import Settings
    for url in ("postgres://u:p@h/db?sslmode=require", "postgresql://u:p@h/db?sslmode=require"):
        assert Settings(database_url=url, _env_file=None).database_url == \
            "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert Settings(database_url="sqlite:///./x.db", _env_file=None).database_url == "sqlite:///./x.db"
