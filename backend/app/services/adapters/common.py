"""Shared pieces for public-dataset adapters.

An adapter turns a public dataset into CSV files shaped like the NexusIQ templates (docs/DATA_TEMPLATES.md), so the
data enters through the normal upload -> mapping -> validation -> commit pipeline like any user file. Adapters never
write to the database.

Rules every adapter follows:
* Only values present in the source are emitted. Anything the source lacks is either left out or, when a template
  requires it (product unit cost), filled by a named, recorded assumption.
* Every dropped source row is counted by reason in the manifest.
* Output is deterministic for the same source and options.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

# Upload limits of the ingestion pipeline (parsing.MAX_ROWS = 200,000; max_upload_mb = 20). Parts stay well below.
PART_MAX_ROWS = 100_000
PART_MAX_BYTES = 18 * 1024 * 1024

# Template commit order, so references resolve (masters before transactions, invoices before payments).
UPLOAD_ORDER = ["suppliers", "customers", "products", "cash_balance", "inventory_snapshot", "purchase_orders",
                "goods_receipts", "sales_orders", "fulfilments", "invoices", "payments", "event_log"]


def money(x: float | Decimal, places: str = "0.01") -> str:
    return str(Decimal(str(x)).quantize(Decimal(places), rounding=ROUND_HALF_UP))


def qty(x: float | Decimal) -> str:
    d = Decimal(str(x)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP).normalize()
    return format(d, "f")


def assumed_cost(price: float, margin: float) -> str:
    """Unit cost when the source has none: price x (1 - assumed gross margin). Always recorded as an assumption."""
    return money(Decimal(str(price)) * (Decimal(1) - Decimal(str(margin))))


def file_md5(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.md5()  # noqa: S324 - integrity fingerprint matching the publishers' checksums, not security
    with path.open("rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def to_csv_parts(rows: list[dict[str, Any]], columns: list[str]) -> list[bytes]:
    """Serialise rows to one or more CSV payloads, each within the upload row and size limits."""
    parts: list[bytes] = []
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n", extrasaction="raise")
    w.writeheader()
    header = buf.getvalue()
    n = 0
    for r in rows:
        w.writerow({c: "" if r.get(c) is None else r[c] for c in columns})
        n += 1
        if n >= PART_MAX_ROWS or buf.tell() >= PART_MAX_BYTES:
            parts.append(buf.getvalue().encode("utf-8"))
            buf.seek(0)
            buf.truncate()
            buf.write(header)
            n = 0
    if n or not parts:
        parts.append(buf.getvalue().encode("utf-8"))
    return parts


@dataclass
class Conversion:
    """Result of an adapter run, before it is written to disk."""

    dataset: str
    files: dict[str, tuple[list[str], list[dict[str, Any]]]] = field(default_factory=dict)  # kind -> (columns, rows)
    extras: dict[str, tuple[list[str], list[dict[str, Any]]]] = field(default_factory=dict)  # not for upload
    dropped: Counter = field(default_factory=Counter)
    stats: dict[str, Any] = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)
    options: dict[str, Any] = field(default_factory=dict)

    def add(self, kind: str, columns: list[str], rows: list[dict[str, Any]]) -> None:
        if rows:
            self.files[kind] = (columns, rows)

    def drop(self, reason: str, n: int = 1) -> None:
        if n:
            self.dropped[reason] += int(n)


@dataclass(frozen=True)
class SourceInfo:
    name: str
    title: str
    publisher: str
    url: str
    licence: str
    citation: str
    currency: str | None
    timezone: str
    synthetic: bool = False


def write_output(conv: Conversion, info: SourceInfo, sources: list[Path], out_dir: Path) -> dict[str, Any]:
    """Write the template CSVs (split into parts), extras and manifest.json. Returns the manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.csv"):
        old.unlink()
    for old in (out_dir / "extras").glob("*.csv") if (out_dir / "extras").exists() else []:
        old.unlink()
    outputs = []
    for kind in sorted(conv.files, key=lambda k: UPLOAD_ORDER.index(k) if k in UPLOAD_ORDER else 99):
        cols, rows = conv.files[kind]
        parts = to_csv_parts(rows, cols)
        for i, payload in enumerate(parts, 1):
            name = f"{info.name}_{kind}.csv" if len(parts) == 1 else f"{info.name}_{kind}_part{i:02d}.csv"
            (out_dir / name).write_bytes(payload)
            outputs.append({"file": name, "template": kind, "rows": payload.count(b"\n") - 1,
                            "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()})
    extras = []
    if conv.extras:
        (out_dir / "extras").mkdir(exist_ok=True)
        for name, (cols, rows) in conv.extras.items():
            payload = _single_csv(rows, cols)
            (out_dir / "extras" / f"{name}.csv").write_bytes(payload)
            extras.append({"file": f"extras/{name}.csv", "rows": len(rows), "note": "reference only; not a template"})
    manifest = {
        "dataset": info.name,
        "title": info.title,
        "publisher": info.publisher,
        "url": info.url,
        "licence": info.licence,
        "citation": info.citation,
        "is_synthetic": info.synthetic,
        "organization_currency": info.currency,
        "organization_timezone": info.timezone,
        "sources": [{"file": p.name, "bytes": p.stat().st_size, "md5": file_md5(p)} for p in sources],
        "options": conv.options,
        "stats": conv.stats,
        "dropped_source_rows": dict(sorted(conv.dropped.items())),
        "assumptions": conv.assumptions,
        "upload_order": outputs,
        "extras": extras,
        "converted_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    return manifest


def _single_csv(rows: list[dict[str, Any]], cols: list[str]) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({c: "" if r.get(c) is None else r[c] for c in cols})
    return buf.getvalue().encode("utf-8")
