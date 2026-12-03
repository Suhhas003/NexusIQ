"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { StatusBadge, SyntheticBadge, Table, Td, fmtBytes, fmtDate } from "@/components/data";
import { Alert, Badge, Card, Spinner } from "@/components/ui";
import { errorMessage, type DatasetDetail } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function DatasetPage() {
  const { id } = useParams<{ id: string }>();
  const { api } = useAuth();
  const [ds, setDs] = useState<DatasetDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.dataset(id).then(setDs).catch((e) => setError(errorMessage(e)));
  }, [api, id]);

  if (error) return <Alert>{error}</Alert>;
  if (!ds) return <Spinner />;

  return (
    <div className="max-w-6xl space-y-6">
      <header>
        <p className="text-sm"><Link className="text-brand-700 underline" href="/app/datasets">Dataset Catalogue</Link></p>
        <h1 className="mt-1 text-2xl font-semibold text-ink">{ds.name}</h1>
        <div className="mt-2 flex flex-wrap gap-2">
          <Badge tone="brand">{ds.kind}</Badge>
          <SyntheticBadge synthetic={ds.is_synthetic} />
        </div>
        {ds.description && <p className="mt-2 text-sm text-slate-600">{ds.description}</p>}
      </header>
      <Card title={`Versions (${ds.versions.length})`}>
        <Table head={["Version", "Status", "File", "Size", "SHA-256", "Rows", "Accepted", "Rejected", "Warnings", "Uploaded", "Committed"]}>
          {[...ds.versions].reverse().map((v) => (
            <tr key={v.id}>
              <Td><Link className="font-medium text-brand-700 underline" href={`/app/datasets/versions/${v.id}`}>v{v.version_no}</Link></Td>
              <Td><StatusBadge status={v.status} /></Td>
              <Td>{v.source_filename}</Td>
              <Td>{fmtBytes(v.file_size_bytes)}</Td>
              <Td><code className="text-xs" title={v.file_sha256}>{v.file_sha256.slice(0, 12)}…</code></Td>
              <Td>{v.row_count}</Td>
              <Td>{v.accepted_rows}</Td>
              <Td className={v.rejected_rows ? "text-red-700" : ""}>{v.rejected_rows}</Td>
              <Td className={v.warning_count ? "text-amber-700" : ""}>{v.warning_count}</Td>
              <Td>{fmtDate(v.created_at)}</Td>
              <Td>{fmtDate(v.committed_at)}</Td>
            </tr>
          ))}
        </Table>
        <p className="mt-3 text-sm text-slate-600">
          To add a version, upload a new file for this dataset in the{" "}
          <Link className="underline" href="/app/data-hub">Business Data Hub</Link>. Committing a newer version updates
          records with the same business key and leaves the older version&apos;s rows and lineage intact.
        </p>
      </Card>
    </div>
  );
}
