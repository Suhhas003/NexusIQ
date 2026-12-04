import { describe, expect, it, vi } from "vitest";
import { ApiError, createClient, errorMessage } from "./api";
import { validatePassword } from "./validation";
import { NAV } from "./nav";

function mockFetch(status: number, body: unknown) {
  return vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body), { status }));
}

describe("api client", () => {
  it("sends bearer token and org header on org-scoped calls", async () => {
    const f = mockFetch(200, []);
    const api = createClient(() => ({ token: "t0k", orgId: "org-1" }), f as unknown as typeof fetch);
    await api.listMembers("org-1");
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/api\/v1\/organizations\/org-1\/members$/);
    const h = init.headers as Record<string, string>;
    expect(h.Authorization).toBe("Bearer t0k");
    expect(h["X-Org-Id"]).toBe("org-1");
  });

  it("omits org header on non-scoped calls", async () => {
    const f = mockFetch(200, { user: {}, memberships: [] });
    const api = createClient(() => ({ token: "t", orgId: "org-1" }), f as unknown as typeof fetch);
    await api.me();
    const h = (f.mock.calls[0] as unknown as [string, RequestInit])[1].headers as Record<string, string>;
    expect(h["X-Org-Id"]).toBeUndefined();
  });

  it("maps the backend error envelope to ApiError", async () => {
    const f = mockFetch(403, { error: { code: "forbidden", message: "nope", trace_id: "abc" } });
    const api = createClient(() => ({ token: "t", orgId: "o" }), f as unknown as typeof fetch);
    await expect(api.auditLogs()).rejects.toMatchObject({ status: 403, code: "forbidden", traceId: "abc" });
  });

  it("reports network failures clearly", async () => {
    const f = vi.fn(async () => { throw new TypeError("fetch failed"); });
    const api = createClient(() => ({ token: null, orgId: null }), f as unknown as typeof fetch);
    await expect(api.health()).rejects.toMatchObject({ code: "network_error" });
  });

  it("formats validation errors", () => {
    const e = new ApiError(422, "validation_error", "Request validation failed", [
      { loc: ["body", "password"], msg: "too short" },
    ]);
    expect(errorMessage(e)).toBe("password: too short");
  });

  it("handles 204 No Content", async () => {
    const f = vi.fn(async () => new Response(null, { status: 204 }));
    const api = createClient(() => ({ token: "t", orgId: "o" }), f as unknown as typeof fetch);
    await expect(api.removeMember("o", "u")).resolves.toBeUndefined();
  });
});

describe("password rule mirrors backend", () => {
  it.each([
    ["short1!", "Use at least 10 characters."],
    ["onlyletterspassword", "Mix letters with digits or symbols."],
    ["12345678901", "Mix letters with digits or symbols."],
    ["Str0ng-passw0rd!", null],
  ])("%s", (pw, expected) => expect(validatePassword(pw)).toBe(expected));
});

describe("navigation", () => {
  it("covers the 14 in-app screens (15 with auth/workspace) and all five contributions", () => {
    expect(NAV).toHaveLength(14);
    expect(new Set(NAV.map((n) => n.contribution).filter(Boolean))).toEqual(new Set(["C1", "C2", "C3", "C4", "C5"]));
    expect(new Set(NAV.map((n) => n.slug)).size).toBe(NAV.length);
  });
});

describe("data hub client", () => {
  it("uploads as multipart without forcing a JSON content type", async () => {
    const f = mockFetch(201, { version: { id: "v1" } });
    const api = createClient(() => ({ token: "t", orgId: "o" }), f as unknown as typeof fetch);
    await api.upload({ file: new Blob(["sku,name\n"]), filename: "p.csv", kind: "products", datasetName: "Products" });
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/api\/v1\/datasets\/upload$/);
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    const form = init.body as FormData;
    expect(form.get("kind")).toBe("products");
    expect(form.get("dataset_name")).toBe("Products");
    expect(form.has("dataset_id")).toBe(false);
    const h = init.headers as Record<string, string>;
    expect(h["Content-Type"]).toBeUndefined(); // browser sets the multipart boundary
    expect(h["X-Org-Id"]).toBe("o");
  });

  it("returns template CSV as text and builds filtered query strings", async () => {
    const f = vi.fn(async () => new Response("sku,name\n", { status: 200 }));
    const api = createClient(() => ({ token: "t", orgId: "o" }), f as unknown as typeof fetch);
    expect(await api.templateCsv("products")).toBe("sku,name\n");
    await api.versionRows("v1", { status: "rejected", limit: 25 });
    await api.versionIssues("v1", { severity: undefined, offset: 0 });
    const urls = f.mock.calls.map((c) => (c as unknown as [string])[0]);
    expect(urls[1]).toMatch(/\/versions\/v1\/rows\?status=rejected&limit=25$/);
    expect(urls[2]).toMatch(/\/versions\/v1\/issues\?offset=0$/);
  });
});

describe("c1 client", () => {
  it("builds reconciliation, ledger and graph URLs", async () => {
    const f = vi.fn(async () => new Response("{}", { status: 200 }));
    const api = createClient(() => ({ token: "t", orgId: "o" }), f as unknown as typeof fetch);
    await api.startReconciliation();
    await api.runExceptions("r1", { severity: "error", check: undefined, limit: 25 });
    await api.trialBalance("2026-08-31");
    await api.graphNeighborhood("supplier:SUP-03", 2, 80);
    await api.processCase("PO 1/2");
    const calls = f.mock.calls.map((c) => c as unknown as [string, RequestInit]);
    expect(calls[0][1].method).toBe("POST");
    expect(calls[0][0]).toMatch(/\/api\/v1\/reconciliation\/runs$/);
    expect(calls[1][0]).toMatch(/\/reconciliation\/runs\/r1\/exceptions\?severity=error&limit=25$/);
    expect(calls[2][0]).toMatch(/\/ledger\/trial-balance\?as_of=2026-08-31$/);
    expect(calls[3][0]).toMatch(/\/graph\/neighborhood\?node=supplier%3ASUP-03&depth=2&limit=80$/);
    expect(calls[4][0]).toMatch(/\/processes\/cases\/PO%201%2F2$/);
  });
});
