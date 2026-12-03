"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { IssueList, Pager, Stat, StatusBadge, SyntheticBadge, Table, Td, cell, fmtBytes, fmtDate } from "@/components/data";
import { Alert, Badge, Button, Card, Select, Spinner } from "@/components/ui";
import { errorMessage, type Issue, type Job, type Page, type RawRow, type Template, type VersionDetail } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { waitForJob } from "@/lib/jobs";

const EDITABLE = new Set(["uploaded", "validated"]);
const nRows = (n: number) => `${n} row${n === 1 ? "" : "s"}`;

export default function VersionPage() {
  const { id } = useParams<{ id: string }>();
  const { api, can } = useAuth();
  const canUpload = can("data:upload");

  const [d, setD] = useState<VersionDetail | null>(null);
  const [template, setTemplate] = useState<Template | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [savingMap, setSavingMap] = useState(false);

  const [job, setJob] = useState<Job | null>(null);

  const [issueSeverity, setIssueSeverity] = useState("");
  const [issues, setIssues] = useState<Page<Issue> | null>(null);
  const [rowStatus, setRowStatus] = useState("");
  const [rows, setRows] = useState<Page<RawRow> | null>(null);
  const [showNormalized, setShowNormalized] = useState(false);

  const load = useCallback(async () => {
    try {
      const v = await api.version(id);
      setD(v);
      setMapping(v.version.mapping);
      const ts = await api.templates();
      setTemplate(ts.find((t) => t.kind === v.dataset.kind) ?? null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [api, id]);

  const loadIssues = useCallback((offset = 0) => {
    api.versionIssues(id, { severity: issueSeverity || undefined, limit: 25, offset }).then(setIssues)
      .catch((e) => setError(errorMessage(e)));
  }, [api, id, issueSeverity]);

  const loadRows = useCallback((offset = 0) => {
    api.versionRows(id, { status: rowStatus || undefined, limit: 25, offset }).then(setRows)
      .catch((e) => setError(errorMessage(e)));
  }, [api, id, rowStatus]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { loadIssues(); }, [loadIssues, d?.version.validated_at]);
  useEffect(() => { loadRows(); }, [loadRows, d?.version.validated_at]);

  async function saveMapping() {
    setSavingMap(true);
    setError(null);
    setNotice(null);
    try {
      const clean = Object.fromEntries(Object.entries(mapping).filter(([, c]) => c));
      const v = await api.setMapping(id, clean);
      setD(v);
      setMapping(v.version.mapping);
      setNotice(v.version.status === "validated" ? "Mapping saved and the file re-validated." : "Mapping saved.");
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSavingMap(false);
    }
  }

  async function commit() {
    setError(null);
    setNotice(null);
    try {
      const done = await waitForJob(api.job, await api.commitVersion(id), setJob);
      if (done.status === "failed") setError(`Commit failed: ${done.error}`);
      else setNotice("Committed. Accepted rows are now business records linked to this version.");
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  if (!d) return error ? <Alert>{error}</Alert> : <Spinner />;
  const v = d.version;
  const editable = canUpload && EDITABLE.has(v.status);
  const committing = job !== null && (job.status === "queued" || job.status === "running");
  const mappingDirty = JSON.stringify(Object.fromEntries(Object.entries(mapping).filter(([, c]) => c))) !== JSON.stringify(v.mapping);
  const fields = d.profile.fields ?? {};

  return (
    <div className="max-w-6xl space-y-6">
      <header>
        <p className="text-sm">
          <Link className="text-brand-700 underline" href="/app/datasets">Dataset Catalogue</Link> /{" "}
          <Link className="text-brand-700 underline" href={`/app/datasets/${d.dataset.id}`}>{d.dataset.name}</Link>
        </p>
        <h1 className="mt-1 text-2xl font-semibold text-ink">Version {v.version_no}</h1>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-slate-600">
          <StatusBadge status={v.status} />
          <Badge tone="brand">{d.dataset.kind}</Badge>
          <SyntheticBadge synthetic={d.dataset.is_synthetic} />
          <span>{v.source_filename} · {fmtBytes(v.file_size_bytes)} · uploaded {fmtDate(v.created_at)}</span>
          <code className="text-xs" title="SHA-256 of the uploaded file">{v.file_sha256.slice(0, 16)}…</code>
        </div>
      </header>

      {error && <Alert>{error}</Alert>}
      {notice && <Alert kind="success">{notice}</Alert>}
      {v.status === "failed" && v.error && <Alert>Last commit attempt failed: {v.error}</Alert>}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Rows in file" value={v.row_count} />
        <Stat label="Accepted" value={v.status === "uploaded" ? "—" : v.accepted_rows} tone="green" />
        <Stat label="Rejected (errors)" value={v.status === "uploaded" ? "—" : v.rejected_rows} tone={v.rejected_rows ? "red" : undefined} />
        <Stat label="Warnings" value={v.status === "uploaded" ? "—" : v.warning_count} tone={v.warning_count ? "amber" : undefined} />
      </div>

      {(v.status === "validated" || committing) && (
        <Card title="Commit">
          <p className="text-sm text-slate-700">
            Committing writes <strong>{nRows(v.accepted_rows)}</strong> (accepted) as business records, updating any
            record with the same business key. Rejected rows ({v.rejected_rows}) are not committed; they stay here with
            their errors. Rows with warnings are committed and keep their warnings. The file is re-validated first,
            because reference checks depend on what has been committed since.
          </p>
          <div className="mt-3 flex items-center gap-3">
            <Button onClick={commit} disabled={!canUpload || committing || v.accepted_rows === 0}>
              {committing ? "Committing…" : `Commit ${nRows(v.accepted_rows)}`}
            </Button>
            {job && <StatusBadge status={job.status} />}
          </div>
        </Card>
      )}

      {template && (
        <Card title="Column mapping" actions={editable && (
          <div className="flex gap-2">
            <Button variant="secondary" disabled={savingMap} onClick={() => setMapping(d.suggested_mapping)}>Use suggestion</Button>
            <Button disabled={savingMap || !mappingDirty} onClick={saveMapping}>{savingMap ? "Saving…" : "Save and validate"}</Button>
          </div>
        )}>
          {d.mapping_problems.length > 0 && (
            <div className="mb-3"><Alert kind="warning">{d.mapping_problems.join(" ")}</Alert></div>
          )}
          <Table head={["Template field", "Type", "Required", "Source column"]}>
            {template.fields.map((f) => (
              <tr key={f.name}>
                <Td><code>{f.name}</code></Td>
                <Td>{f.type}</Td>
                <Td>{f.required ? "yes" : ""}</Td>
                <Td>
                  {editable ? (
                    <Select id={`map-${f.name}`} aria-label={`Source column for ${f.name}`} value={mapping[f.name] ?? ""}
                      onChange={(e) => setMapping({ ...mapping, [f.name]: e.target.value })}>
                      <option value="">— not mapped —</option>
                      {v.source_columns.map((c) => <option key={c} value={c}>{c}</option>)}
                    </Select>
                  ) : (v.mapping[f.name] ?? <span className="text-slate-400">not mapped</span>)}
                </Td>
              </tr>
            ))}
          </Table>
          {v.source_columns.filter((c) => !Object.values(v.mapping).includes(c)).length > 0 && (
            <p className="mt-2 text-xs text-slate-500">
              Unmapped source columns (kept in the raw rows, not imported):{" "}
              {v.source_columns.filter((c) => !Object.values(v.mapping).includes(c)).join(", ")}
            </p>
          )}
        </Card>
      )}

      {v.status !== "uploaded" && (
        <>
          <Card title="Validation issues" actions={
            <Select id="sev" aria-label="Severity" value={issueSeverity} onChange={(e) => setIssueSeverity(e.target.value)}>
              <option value="">All severities</option>
              <option value="error">Errors (row rejected)</option>
              <option value="warning">Warnings (row kept, flagged)</option>
            </Select>
          }>
            {d.profile.issue_counts && Object.keys(d.profile.issue_counts).length > 0 && (
              <div className="mb-3 flex flex-wrap gap-2">
                {Object.entries(d.profile.issue_counts).map(([code, n]) => (
                  <Badge key={code}>{code}: {n}</Badge>
                ))}
              </div>
            )}
            {!issues ? <Spinner /> : (
              <>
                <Table head={["Row", "Severity", "Field", "Code", "Message"]} empty={issues.items.length === 0}>
                  {issues.items.map((i) => (
                    <tr key={i.id}>
                      <Td>{i.row_number ?? "file"}</Td>
                      <Td><StatusBadge status={i.severity} /></Td>
                      <Td>{i.field ?? "—"}</Td>
                      <Td><code className="text-xs">{i.code}</code></Td>
                      <td className="px-3 py-1.5 text-slate-700">{i.message}</td>
                    </tr>
                  ))}
                </Table>
                <Pager page={issues} onPage={loadIssues} />
              </>
            )}
          </Card>

          <Card title="Rows" actions={
            <div className="flex items-center gap-3">
              <label className="flex items-center gap-1 text-sm text-slate-600">
                <input type="checkbox" checked={showNormalized} onChange={(e) => setShowNormalized(e.target.checked)} />
                Show normalized values
              </label>
              <Select id="rowstatus" aria-label="Row status" value={rowStatus} onChange={(e) => setRowStatus(e.target.value)}>
                <option value="">All rows</option>
                <option value="accepted">Accepted</option>
                <option value="rejected">Rejected</option>
              </Select>
            </div>
          }>
            <p className="mb-2 text-xs text-slate-500">
              {showNormalized
                ? "Normalized values: typed, mapped to template fields, dates in ISO, timestamps in UTC, amounts to 4 decimals."
                : "Source values exactly as they appear in the file."}
            </p>
            {!rows ? <Spinner /> : <RowsTable rows={rows.items} normalized={showNormalized} />}
            {rows && <Pager page={rows} onPage={loadRows} />}
          </Card>

          <Card title="Field profile">
            <Table head={["Field", "Present", "Missing", "Missing %", "Distinct", "Min", "Max", "Sum"]}>
              {Object.entries(fields).map(([name, f]) => (
                <tr key={name}>
                  <Td><code>{name}</code></Td>
                  <Td>{f.present}</Td>
                  <Td className={f.missing ? "text-amber-700" : ""}>{f.missing}</Td>
                  <Td>{f.missing_pct}</Td>
                  <Td>{f.distinct}</Td>
                  <Td>{cell(f.min)}</Td>
                  <Td>{cell(f.max)}</Td>
                  <Td>{cell(f.sum)}</Td>
                </tr>
              ))}
            </Table>
            <p className="mt-2 text-xs text-slate-500">Computed by the backend over all rows in this version, including rejected rows where the value could be parsed.</p>
          </Card>
        </>
      )}

      <Card title="Lineage">
        <ol className="space-y-2">
          {d.lineage.map((l, i) => (
            <li key={i} className="rounded-md border border-slate-200 p-2 text-sm">
              <span className="font-medium">{i + 1}. {l.step.replaceAll("_", " ")}</span>{" "}
              <span className="text-slate-500">{fmtDate(l.at)}</span>
              {Object.keys(l.details).length > 0 && (
                <pre className="mt-1 overflow-x-auto whitespace-pre-wrap text-xs text-slate-600">{JSON.stringify(l.details, null, 1)}</pre>
              )}
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}

function RowsTable({ rows, normalized }: { rows: RawRow[]; normalized: boolean }) {
  if (!rows.length) return <Table head={["Row"]} empty>{null}</Table>;
  const pick = (r: RawRow) => (normalized ? r.normalized ?? {} : r.data);
  const cols = Array.from(new Set(rows.flatMap((r) => Object.keys(pick(r)))));
  return (
    <Table head={["Row", "Status", ...cols, "Issues"]}>
      {rows.map((r) => (
        <tr key={r.row_number} className={r.status === "rejected" ? "bg-red-50/40" : ""}>
          <Td>{r.row_number}</Td>
          <Td><StatusBadge status={r.status} /></Td>
          {cols.map((c) => <Td key={c}>{cell(pick(r)[c])}</Td>)}
          <td className="min-w-72 px-3 py-1.5 align-top"><IssueList issues={r.errors} /></td>
        </tr>
      ))}
    </Table>
  );
}
