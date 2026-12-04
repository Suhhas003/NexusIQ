"use client";

import { useCallback, useEffect, useState } from "react";
import { Building2, ScrollText, Users } from "lucide-react";
import { Alert, Badge, Button, Card, Field, PageHeader, Select, Spinner } from "@/components/ui";
import { errorMessage, type AuditLog, type Member, type Organization, type Page, type Role } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const ROLES: Role[] = ["owner", "admin", "finance_manager", "operations_manager", "analyst"];
const label = (r: string) => r.replace("_", " ");

export default function SettingsPage() {
  const { api, currentOrg, can, refresh, me } = useAuth();
  const orgId = currentOrg!.organization_id;

  const [org, setOrg] = useState<Organization | null>(null);
  const [members, setMembers] = useState<Member[] | null>(null);
  const [logs, setLogs] = useState<Page<AuditLog> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [newMember, setNewMember] = useState<{ email: string; role: Role }>({ email: "", role: "analyst" });
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [o, m] = await Promise.all([api.getOrganization(orgId), api.listMembers(orgId)]);
      setOrg(o);
      setMembers(m);
      if (can("audit:read")) setLogs(await api.auditLogs(25, 0));
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [api, orgId, can]);

  useEffect(() => { load(); }, [load]);

  async function run(fn: () => Promise<unknown>, ok: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await fn();
      setNotice(ok);
      await load();
      await refresh();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  if (!org || !members) {
    return error ? <Alert>{error}</Alert> : <Spinner />;
  }

  const canManage = can("org:manage_members");
  const canSettings = can("settings:manage");

  return (
    <div className="max-w-5xl space-y-6">
      <PageHeader title="Settings" subtitle="Organization profile, members and roles, and the audit trail." />
      {error && <Alert>{error}</Alert>}
      {notice && <Alert kind="success">{notice}</Alert>}

      <Card title="Organization" icon={Building2}>
        <form
          className="grid gap-4 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            run(() => api.updateOrganization(orgId, { name: org.name, base_currency: org.base_currency, timezone: org.timezone }),
                "Organization updated.");
          }}
        >
          <Field id="o-name" label="Name" value={org.name} disabled={!canSettings}
                 onChange={(e) => setOrg({ ...org, name: e.target.value })} />
          <Field id="o-cur" label="Base currency (ISO-4217)" value={org.base_currency} maxLength={3} disabled={!canSettings}
                 onChange={(e) => setOrg({ ...org, base_currency: e.target.value.toUpperCase() })} />
          <Field id="o-tz" label="Timezone" value={org.timezone} disabled={!canSettings}
                 onChange={(e) => setOrg({ ...org, timezone: e.target.value })} />
          <Field id="o-ind" label="Industry" value={org.industry} disabled />
          {canSettings && <div><Button type="submit" disabled={busy}>Save</Button></div>}
        </form>
      </Card>

      <Card title={`Members (${members.length})`} icon={Users}>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase text-slate-500">
              <tr><th className="py-2 pr-4">Name</th><th className="py-2 pr-4">Email</th><th className="py-2 pr-4">Role</th><th /></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {members.map((m) => (
                <tr key={m.user_id}>
                  <td className="py-2 pr-4">{m.full_name}{m.user_id === me?.user.id && <span className="text-slate-400"> (you)</span>}</td>
                  <td className="py-2 pr-4">{m.email}</td>
                  <td className="py-2 pr-4">
                    {canManage ? (
                      <Select id={`role-${m.user_id}`} aria-label={`Role for ${m.email}`} value={m.role} disabled={busy}
                              onChange={(e) => run(() => api.changeRole(orgId, m.user_id, e.target.value as Role), "Role updated.")}>
                        {ROLES.map((r) => <option key={r} value={r}>{label(r)}</option>)}
                      </Select>
                    ) : <Badge>{label(m.role)}</Badge>}
                  </td>
                  <td className="py-2 text-right">
                    {canManage && (
                      <Button variant="danger" disabled={busy}
                              onClick={() => { if (confirm(`Remove ${m.email} from ${org.name}?`)) run(() => api.removeMember(orgId, m.user_id), "Member removed."); }}>
                        Remove
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {canManage && (
          <form className="mt-4 grid gap-3 sm:grid-cols-[1fr_200px_auto] sm:items-end"
                onSubmit={(e) => { e.preventDefault(); run(() => api.addMember(orgId, newMember.email, newMember.role), "Member added.").then(() => setNewMember({ email: "", role: "analyst" })); }}>
            <Field id="nm-email" label="Add registered user by email" type="email" value={newMember.email}
                   onChange={(e) => setNewMember({ ...newMember, email: e.target.value })} />
            <Select id="nm-role" label="Role" value={newMember.role}
                    onChange={(e) => setNewMember({ ...newMember, role: e.target.value as Role })}>
              {ROLES.map((r) => <option key={r} value={r}>{label(r)}</option>)}
            </Select>
            <Button type="submit" disabled={busy || !newMember.email}>Add member</Button>
          </form>
        )}
      </Card>

      {logs && (
        <Card title={`Audit trail (latest ${logs.items.length} of ${logs.total})`} icon={ScrollText}>
          {logs.items.length === 0 ? <p className="text-sm text-slate-500">No audit events yet.</p> : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase text-slate-500">
                  <tr><th className="py-2 pr-4">Time (UTC)</th><th className="py-2 pr-4">Action</th><th className="py-2 pr-4">Target</th><th className="py-2">Details</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {logs.items.map((l) => (
                    <tr key={l.id}>
                      <td className="whitespace-nowrap py-2 pr-4 text-slate-500">{new Date(l.created_at).toISOString().replace("T", " ").slice(0, 19)}</td>
                      <td className="py-2 pr-4 font-mono text-xs">{l.action}</td>
                      <td className="py-2 pr-4 text-xs">{l.target_type}</td>
                      <td className="py-2 font-mono text-xs text-slate-600">{JSON.stringify(l.details)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
