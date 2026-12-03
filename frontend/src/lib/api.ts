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

// ---------- Phase 2: Business Data Hub ----------

export interface FieldSpec {
  name: string;
  type: string;
  required: boolean;
  description: string;
  min: number | null;
  max: number | null;
  choices: string[];
}

export interface Template {
  kind: string;
  label: string;
  process: string;
  description: string;
  key: string[];
  references: { field: string; entity: string; entity_field: string }[];
  fields: FieldSpec[];
}

export type VersionStatus = "uploaded" | "validated" | "committing" | "committed" | "failed";

export interface DatasetVersion {
  id: string;
  dataset_id: string;
  version_no: number;
  status: VersionStatus;
  source_filename: string;
  file_sha256: string;
  file_size_bytes: number;
  source_columns: string[];
  mapping: Record<string, string>;
  row_count: number;
  accepted_rows: number;
  rejected_rows: number;
  warning_count: number;
  uploaded_by: string | null;
  created_at: string;
  validated_at: string | null;
  committed_at: string | null;
  error: string | null;
}

export interface Dataset {
  id: string;
  name: string;
  kind: string;
  description: string | null;
  is_synthetic: boolean;
  created_at: string;
  latest_version: DatasetVersion | null;
  version_count: number;
}

export interface DatasetDetail extends Dataset {
  versions: DatasetVersion[];
}

export interface RowIssue {
  field: string | null;
  code: string;
  severity: "error" | "warning";
  message: string;
}

export interface RawRow {
  row_number: number;
  status: "accepted" | "rejected" | "pending";
  data: Record<string, string | null>;
  normalized: Record<string, unknown> | null;
  errors: RowIssue[];
}

export interface FieldProfile {
  present: number;
  missing: number;
  missing_pct: number;
  distinct: number;
  min?: string | number | null;
  max?: string | number | null;
  sum?: string | null;
}

export interface Profile {
  fields?: Record<string, FieldProfile>;
  issue_counts?: Record<string, number>;
  freshness?: Record<string, unknown>;
  [k: string]: unknown;
}

export interface LineageStep {
  step: string;
  details: Record<string, unknown>;
  at: string;
}

export interface VersionDetail {
  version: DatasetVersion;
  dataset: Dataset;
  suggested_mapping: Record<string, string>;
  mapping_problems: string[];
  profile: Profile;
  lineage: LineageStep[];
  preview: RawRow[];
}

export interface Issue {
  id: string;
  row_number: number | null;
  field: string | null;
  code: string;
  severity: "error" | "warning";
  message: string;
}

export interface Job {
  id: string;
  kind: string;
  status: "queued" | "running" | "succeeded" | "failed";
  progress: number;
  params: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface UploadInput {
  file: File | Blob;
  filename: string;
  kind: string;
  datasetId?: string;
  datasetName?: string;
  description?: string;
}

const qs = (params: Record<string, string | number | undefined>) => {
  const e = Object.entries(params).filter(([, v]) => v !== undefined && v !== "");
  return e.length ? "?" + e.map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`).join("&") : "";
};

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
  async function request<T>(method: string, path: string, body?: unknown, orgScoped = true, raw = false): Promise<T> {
    const { token, orgId } = getSession();
    const isForm = typeof FormData !== "undefined" && body instanceof FormData;
    const headers: Record<string, string> = { Accept: raw ? "*/*" : "application/json" };
    if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
    if (token) headers["Authorization"] = `Bearer ${token}`;
    if (orgScoped && orgId) headers["X-Org-Id"] = orgId;

    let res: Response;
    try {
      res = await fetchImpl(`${API_BASE}${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
      });
    } catch {
      throw new ApiError(0, "network_error", `Cannot reach the NexusIQ API at ${API_BASE}. Is the backend running?`);
    }
    if (res.status === 204) return undefined as T;
    const text = await res.text();
    if (raw && res.ok) return text as T;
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

    // Business Data Hub
    templates: () => request<Template[]>("GET", "/api/v1/datasets/templates"),
    templateCsv: (kind: string) =>
      request<string>("GET", `/api/v1/datasets/templates/${encodeURIComponent(kind)}.csv`, undefined, true, true),
    upload: (u: UploadInput) => {
      const f = new FormData();
      f.append("file", u.file, u.filename);
      f.append("kind", u.kind);
      if (u.datasetId) f.append("dataset_id", u.datasetId);
      if (u.datasetName) f.append("dataset_name", u.datasetName);
      if (u.description) f.append("description", u.description);
      return request<VersionDetail>("POST", "/api/v1/datasets/upload", f);
    },
    datasets: (limit = 50, offset = 0) => request<Page<Dataset>>("GET", `/api/v1/datasets${qs({ limit, offset })}`),
    dataset: (id: string) => request<DatasetDetail>("GET", `/api/v1/datasets/${id}`),
    version: (id: string) => request<VersionDetail>("GET", `/api/v1/datasets/versions/${id}`),
    setMapping: (id: string, mapping: Record<string, string>) =>
      request<VersionDetail>("PUT", `/api/v1/datasets/versions/${id}/mapping`, { mapping }),
    versionRows: (id: string, p: { status?: string; limit?: number; offset?: number } = {}) =>
      request<Page<RawRow>>("GET", `/api/v1/datasets/versions/${id}/rows${qs(p)}`),
    versionIssues: (id: string, p: { severity?: string; code?: string; limit?: number; offset?: number } = {}) =>
      request<Page<Issue>>("GET", `/api/v1/datasets/versions/${id}/issues${qs(p)}`),
    commitVersion: (id: string) => request<Job>("POST", `/api/v1/datasets/versions/${id}/commit`),
    job: (id: string) => request<Job>("GET", `/api/v1/jobs/${id}`),
    loadDemo: (seed?: number) => request<Job>("POST", `/api/v1/demo/abc-retail${qs({ seed })}`),
    entityCounts: () => request<Record<string, number>>("GET", "/api/v1/entities"),
    entityRows: (entity: string, limit = 50, offset = 0) =>
      request<Page<Record<string, unknown>>>("GET", `/api/v1/entities/${encodeURIComponent(entity)}${qs({ limit, offset })}`),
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
