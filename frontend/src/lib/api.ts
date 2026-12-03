/**
 * Typed client for the NexusIQ FastAPI backend.
 * All numbers shown in the UI must come from these calls — the frontend never computes business truth.
 */

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");

export type Role = "admin" | "owner" | "finance_manager" | "operations_manager" | "analyst";

export interface User {
  id: string;
  email: string;
  full_name: string;
  created_at: string;
}

export interface OrgMembership {
  organization_id: string;
  organization_name: string;
  role: Role;
  permissions: string[];
}

export interface Me {
  user: User;
  memberships: OrgMembership[];
}

export interface Organization {
  id: string;
  name: string;
  industry: string;
  base_currency: string;
  timezone: string;
  created_at: string;
}

export interface Member {
  user_id: string;
  email: string;
  full_name: string;
  role: Role;
  joined_at: string;
}

export interface AuditLog {
  id: string;
  actor_user_id: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  details: Record<string, unknown>;
  trace_id: string | null;
  created_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Health {
  status: "ok" | "degraded";
  version: string;
  environment: string;
  database: { ok: boolean; dialect: string; error: string | null };
  time: string;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
    public traceId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface Session {
  token: string | null;
  orgId: string | null;
}

type Fetch = typeof fetch;

export function createClient(getSession: () => Session, fetchImpl: Fetch = (...a) => fetch(...a)) {
  async function request<T>(method: string, path: string, body?: unknown, orgScoped = true): Promise<T> {
    const { token, orgId } = getSession();
    const headers: Record<string, string> = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (token) headers["Authorization"] = `Bearer ${token}`;
    if (orgScoped && orgId) headers["X-Org-Id"] = orgId;

    let res: Response;
    try {
      res = await fetchImpl(`${API_BASE}${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new ApiError(0, "network_error", `Cannot reach the NexusIQ API at ${API_BASE}. Is the backend running?`);
    }
    if (res.status === 204) return undefined as T;
    const text = await res.text();
    let data: unknown = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }
    if (!res.ok) {
      const err = (data as { error?: { code?: string; message?: string; details?: unknown; trace_id?: string } })?.error;
      throw new ApiError(
        res.status,
        err?.code ?? "http_error",
        err?.message ?? `Request failed (${res.status})`,
        err?.details,
        err?.trace_id,
      );
    }
    return data as T;
  }

  return {
    health: () => request<Health>("GET", "/health", undefined, false),
    register: (email: string, full_name: string, password: string) =>
      request<User>("POST", "/api/v1/auth/register", { email, full_name, password }, false),
    login: (email: string, password: string) =>
      request<{ access_token: string; expires_in: number }>("POST", "/api/v1/auth/login", { email, password }, false),
    me: () => request<Me>("GET", "/api/v1/auth/me", undefined, false),
    createOrganization: (body: { name: string; base_currency?: string; timezone?: string; industry?: string }) =>
      request<Organization>("POST", "/api/v1/organizations", body, false),
    getOrganization: (id: string) => request<Organization>("GET", `/api/v1/organizations/${id}`),
    updateOrganization: (id: string, body: Partial<Omit<Organization, "id" | "created_at">>) =>
      request<Organization>("PATCH", `/api/v1/organizations/${id}`, body),
    listMembers: (orgId: string) => request<Member[]>("GET", `/api/v1/organizations/${orgId}/members`),
    addMember: (orgId: string, email: string, role: Role) =>
      request<Member>("POST", `/api/v1/organizations/${orgId}/members`, { email, role }),
    changeRole: (orgId: string, userId: string, role: Role) =>
      request<Member>("PATCH", `/api/v1/organizations/${orgId}/members/${userId}`, { role }),
    removeMember: (orgId: string, userId: string) =>
      request<void>("DELETE", `/api/v1/organizations/${orgId}/members/${userId}`),
    auditLogs: (limit = 50, offset = 0) =>
      request<Page<AuditLog>>("GET", `/api/v1/audit-logs?limit=${limit}&offset=${offset}`),
  };
}

export type ApiClient = ReturnType<typeof createClient>;

/** Human-readable error text for any thrown value. */
export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.code === "validation_error" && Array.isArray(e.details)) {
      return (e.details as { loc: string[]; msg: string }[])
        .map((d) => `${d.loc.filter((l) => l !== "body").join(".")}: ${d.msg}`)
        .join("; ");
    }
    return e.message;
  }
  return e instanceof Error ? e.message : "Unexpected error";
}
