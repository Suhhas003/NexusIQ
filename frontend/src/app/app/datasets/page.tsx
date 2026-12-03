"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Pager, StatusBadge, SyntheticBadge, Table, Td, fmtDate } from "@/components/data";
import { Alert, Card, Spinner } from "@/components/ui";
import { errorMessage, type Dataset, type Page } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function DatasetCataloguePage() {
  const { api } = useAuth();
  const [page, setPage] = useState<Page<Dataset> | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback((offset = 0) => {
    api.datasets(25, offset).then(setPage).catch((e) => setError(errorMessage(e)));
  }, [api]);
  useEffect(() => load(), [load]);

  return (
    <div className="max-w-6xl space-y-6">
      <header>
        <h1 className="text-2xl font-semibold text-ink">Dataset Catalogue</h1>
        <p className="mt-1 text-sm text-slate-600">
          Every imported dataset with its versions. Open a dataset to see each version&apos;s validation report,
          rejected rows, field profile and lineage.
        </p>
      </header>
      {error && <Alert>{error}</Alert>}
      <Card>
        {!page ? <Spinner /> : page.total === 0 ? (
          <Alert kind="info">
            No datasets yet. Upload a file or load the synthetic demo in the{" "}
            <Link className="underline" href="/app/data-hub">Business Data Hub</Link>.
          </Alert>
        ) : (
          <>
            <Table head={["Dataset", "Template", "Versions", "Latest", "Status", "Rows", "Accepted", "Rejected", "Warnings", "Uploaded"]}>
              {page.items.map((d) => {
                const v = d.latest_version;
                return (
                  <tr key={d.id}>
                    <Td>
                      <Link className="font-medium text-brand-700 underline" href={`/app/datasets/${d.id}`}>{d.name}</Link>{" "}
                      <SyntheticBadge synthetic={d.is_synthetic} />
                    </Td>
                    <Td>{d.kind}</Td>
                    <Td>{d.version_count}</Td>
                    <Td>{v ? <Link className="underline" href={`/app/datasets/versions/${v.id}`}>v{v.version_no}</Link> : "—"}</Td>
                    <Td>{v ? <StatusBadge status={v.status} /> : "—"}</Td>
                    <Td>{v?.row_count ?? "—"}</Td>
                    <Td>{v?.accepted_rows ?? "—"}</Td>
                    <Td className={v?.rejected_rows ? "text-red-700" : ""}>{v?.rejected_rows ?? "—"}</Td>
                    <Td className={v?.warning_count ? "text-amber-700" : ""}>{v?.warning_count ?? "—"}</Td>
                    <Td>{fmtDate(v?.created_at)}</Td>
                  </tr>
                );
              })}
            </Table>
            <Pager page={page} onPage={load} />
          </>
        )}
      </Card>
    </div>
  );
}
