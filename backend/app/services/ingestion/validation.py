"""Row validation and data profiling.

Rules (documented in docs/DATA_TEMPLATES.md):
* Dates must be ISO `YYYY-MM-DD` (a midnight time part, as Excel exports, is accepted).
* Datetimes are ISO 8601. Values without an offset are interpreted in the organization's timezone and stored in UTC.
* Decimals use '.' as the decimal point; ',' is accepted only as a thousands separator (e.g. 1,25,000.50).
* Currency must equal the organization's base currency; there is no FX conversion in the MVP.
* Errors reject the row (it is kept, with reasons, but not committed). Warnings keep the row and are reported
  as exceptions (unmatched references, negative stock, promised date before order date, ...).
"""

import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from app.services.ingestion.templates import FieldSpec, Template

_THOUSANDS = re.compile(r"^-?\d{1,3}(,\d{2,3})+(\.\d+)?$")
_INT = re.compile(r"^-?\d+$")


@dataclass
class Issue:
    code: str
    severity: str  # error | warning
    message: str
    field: str | None = None
    row_number: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "severity": self.severity, "message": self.message, "field": self.field}


@dataclass
class RowResult:
    row_number: int
    normalized: dict[str, Any]
    issues: list[Issue] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)


@dataclass
class ValidationResult:
    rows: list[RowResult]
    file_issues: list[Issue]
    profile: dict[str, Any]

    @property
    def accepted(self) -> int:
        return sum(1 for r in self.rows if r.accepted)

    @property
    def rejected(self) -> int:
        return len(self.rows) - self.accepted

    @property
    def warnings(self) -> int:
        return sum(1 for r in self.rows for i in r.issues if i.severity == "warning") + sum(
            1 for i in self.file_issues if i.severity == "warning")


class CoerceError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _parse_decimal(raw: str) -> Decimal:
    s = raw.replace(" ", "")
    if "," in s:
        if not _THOUSANDS.match(s):
            raise CoerceError("invalid_number", f"'{raw}' is not a number (use '.' for decimals)")
        s = s.replace(",", "")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise CoerceError("invalid_number", f"'{raw}' is not a number") from None
    if not d.is_finite():
        raise CoerceError("invalid_number", f"'{raw}' is not a finite number")
    return d


def _parse_date(raw: str) -> date:
    s = raw.strip()
    for suffix in (" 00:00:00", "T00:00:00"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    try:
        return date.fromisoformat(s) if len(s) == 10 else _bad_date(raw)
    except ValueError:
        return _bad_date(raw)


def _bad_date(raw: str):
    raise CoerceError("invalid_date", f"'{raw}' is not an ISO date (YYYY-MM-DD)")


def _parse_datetime(raw: str, tz: ZoneInfo) -> datetime:
    s = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        raise CoerceError("invalid_datetime", f"'{raw}' is not an ISO 8601 date-time") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(UTC)


def coerce(spec: FieldSpec, raw: str, tz: ZoneInfo) -> Any:
    """Convert a non-empty string to the field type; returns a JSON-serialisable value."""
    t = spec.type
    if t == "str":
        if len(raw) > spec.max_length:
            raise CoerceError("too_long", f"longer than {spec.max_length} characters")
        return raw
    if t == "enum":
        v = raw.strip().upper()
        if v not in spec.choices:
            raise CoerceError("invalid_choice", f"'{raw}' must be one of {', '.join(spec.choices)}")
        return v
    if t == "int":
        s = raw.replace(",", "") if _THOUSANDS.match(raw) else raw
        if not _INT.match(s):
            # accept "12.0" from spreadsheets, reject 12.5
            try:
                d = Decimal(s)
            except InvalidOperation:
                raise CoerceError("invalid_integer", f"'{raw}' is not a whole number") from None
            if d != d.to_integral_value():
                raise CoerceError("invalid_integer", f"'{raw}' is not a whole number")
            s = str(int(d))
        v = int(s)
        _bounds(spec, Decimal(v), raw)
        return v
    if t == "decimal":
        d = _parse_decimal(raw)
        _bounds(spec, d, raw)
        return str(d.quantize(Decimal("0.0001")))
    if t == "date":
        return _parse_date(raw).isoformat()
    if t == "datetime":
        return _parse_datetime(raw, tz).isoformat()
    raise AssertionError(t)


def _bounds(spec: FieldSpec, v: Decimal, raw: str) -> None:
    if spec.min is not None and v < Decimal(str(spec.min)):
        raise CoerceError("out_of_range", f"{raw} is below the minimum {spec.min:g}")
    if spec.max is not None and v > Decimal(str(spec.max)):
        raise CoerceError("out_of_range", f"{raw} is above the maximum {spec.max:g}")


def derive_event_id(case_id: str, activity: str, timestamp: str) -> str:
    return "ev-" + hashlib.sha1(f"{case_id}|{activity}|{timestamp}".encode()).hexdigest()[:20]


def validate_rows(
    template: Template,
    rows: list[dict[str, str]],
    mapping: dict[str, str],
    *,
    org_currency: str,
    org_timezone: str,
    known_keys: dict[str, set[str]],
    reference_types: dict[str, dict[str, str]] | None = None,
) -> ValidationResult:
    """Validate mapped rows.

    known_keys: committed business keys per referenced template kind (e.g. {"suppliers": {"S1", ...}}).
    reference_types: optional extra info, e.g. invoice_number -> AP/AR, used for payment direction checks.
    """
    tz = ZoneInfo(org_timezone)
    file_issues: list[Issue] = []
    results: list[RowResult] = []
    has_currency = "currency" in {f.name for f in template.fields}
    if has_currency and "currency" not in mapping:
        file_issues.append(Issue("currency_defaulted", "warning",
                                 f"No currency column mapped; all amounts are recorded in {org_currency}"))

    for idx, src in enumerate(rows, start=1):
        rr = RowResult(idx, {})
        for spec in template.fields:
            col = mapping.get(spec.name)
            raw = (src.get(col) or "").strip() if col else ""
            if raw == "":
                if spec.required:
                    rr.issues.append(Issue("missing_required", "error", f"'{spec.name}' is required", spec.name, idx))
                rr.normalized[spec.name] = None
                continue
            try:
                rr.normalized[spec.name] = coerce(spec, raw, tz)
            except CoerceError as e:
                rr.issues.append(Issue(e.code, "error", f"{spec.name}: {e}", spec.name, idx))
                rr.normalized[spec.name] = None
        if has_currency:
            cur = rr.normalized.get("currency")
            if cur is None and not any(i.field == "currency" for i in rr.issues):
                rr.normalized["currency"] = org_currency
            elif cur is not None and cur.upper() != org_currency:
                rr.issues.append(Issue("currency_mismatch", "error",
                                       f"currency {cur} differs from organization currency {org_currency}; "
                                       "FX conversion is not supported", "currency", idx))
            elif cur is not None:
                rr.normalized["currency"] = cur.upper()
        _domain_checks(template, rr, reference_types or {})
        results.append(rr)

    if template.kind == "event_log":
        for rr in results:
            n = rr.normalized
            if not n.get("event_id") and rr.accepted:
                n["event_id"] = derive_event_id(n["case_id"], n["activity"], n["timestamp"])
            if not n.get("process"):
                n["process"] = "OTHER"

    _duplicate_and_header_checks(template, results)
    _reference_checks(template, results, known_keys)
    return ValidationResult(results, file_issues, build_profile(template, results, len(rows)))


def _domain_checks(t: Template, rr: RowResult, reference_types: dict[str, dict[str, str]]) -> None:
    n, i = rr.normalized, rr.row_number
    if t.kind in ("purchase_orders", "sales_orders"):
        if n.get("promised_date") and n.get("order_date") and n["promised_date"] < n["order_date"]:
            rr.issues.append(Issue("promised_before_order", "warning", "promised_date is before order_date",
                                   "promised_date", i))
    if t.kind == "invoices" and n.get("due_date") and n.get("invoice_date") and n["due_date"] < n["invoice_date"]:
        rr.issues.append(Issue("due_before_invoice", "error", "due_date is before invoice_date", "due_date", i))
    if t.kind == "inventory_snapshot" and n.get("on_hand_qty") is not None and Decimal(n["on_hand_qty"]) < 0:
        rr.issues.append(Issue("negative_stock", "warning",
                               "negative on-hand quantity (backorder) — kept and flagged", "on_hand_qty", i))
    if t.kind == "payments" and n.get("invoice_number") and n.get("direction"):
        inv_type = reference_types.get("invoice_type", {}).get(n["invoice_number"])
        expected = {"AP": "OUT", "AR": "IN"}.get(inv_type or "")
        if expected and n["direction"] != expected:
            rr.issues.append(Issue("direction_mismatch", "error",
                                   f"invoice {n['invoice_number']} is {inv_type}; payment direction must be {expected}",
                                   "direction", i))


def _duplicate_and_header_checks(t: Template, results: list[RowResult]) -> None:
    seen: dict[tuple, int] = {}
    for rr in results:
        if not rr.accepted:
            continue
        key = tuple(rr.normalized.get(k) or ("MAIN" if k == "warehouse" else None) for k in t.key)
        if key in seen:
            rr.issues.append(Issue("duplicate_key", "error",
                                   f"duplicate of row {seen[key]} for key ({', '.join(map(str, key))})",
                                   t.key[0], rr.row_number))
        else:
            seen[key] = rr.row_number
    header_fields = {"purchase_orders": ("po_number", ("supplier_code", "order_date", "currency")),
                     "sales_orders": ("so_number", ("customer_code", "order_date", "currency"))}.get(t.kind)
    if header_fields:
        doc_field, attrs = header_fields
        first: dict[str, RowResult] = {}
        for rr in results:
            if not rr.accepted:
                continue
            doc = rr.normalized[doc_field]
            if doc not in first:
                first[doc] = rr
                continue
            ref = first[doc].normalized
            diff = [a for a in attrs if rr.normalized.get(a) != ref.get(a)]
            if diff:
                rr.issues.append(Issue("header_conflict", "error",
                                       f"{doc_field} {doc}: {', '.join(diff)} differ from row {first[doc].row_number}",
                                       diff[0], rr.row_number))


def _reference_checks(t: Template, results: list[RowResult], known: dict[str, set[str]]) -> None:
    refs = list(t.references)
    if t.kind == "invoices":
        for rr in results:
            if not rr.accepted:
                continue
            n = rr.normalized
            party_kind, doc_kind = ("suppliers", "purchase_orders") if n["invoice_type"] == "AP" else (
                "customers", "sales_orders")
            for fld, kind in (("counterparty_code", party_kind), ("reference_number", doc_kind)):
                if n[fld] not in known.get(kind, set()):
                    rr.issues.append(Issue("unmatched_reference", "warning",
                                           f"{fld} '{n[fld]}' not found in committed {kind}", fld, rr.row_number))
        return
    for rr in results:
        if not rr.accepted:
            continue
        for ref in refs:
            v = rr.normalized.get(ref.field)
            if v is not None and v not in known.get(ref.entity, set()):
                rr.issues.append(Issue("unmatched_reference", "warning",
                                       f"{ref.field} '{v}' not found in committed {ref.entity}", ref.field,
                                       rr.row_number))


def build_profile(t: Template, results: list[RowResult], total_rows: int) -> dict[str, Any]:
    """Per-field completeness, distinctness and ranges over all rows; freshness from date fields."""
    fields: dict[str, Any] = {}
    freshness: dict[str, str] = {}
    for spec in t.fields:
        vals = [r.normalized.get(spec.name) for r in results]
        present = [v for v in vals if v is not None]
        entry: dict[str, Any] = {
            "type": spec.type,
            "required": spec.required,
            "present": len(present),
            "missing": len(vals) - len(present),
            "missing_pct": round(100 * (len(vals) - len(present)) / len(vals), 2) if vals else 0.0,
            "distinct": len(set(map(str, present))),
        }
        if present and spec.type in ("int", "decimal"):
            nums = [Decimal(str(v)) for v in present]
            entry.update(min=str(min(nums)), max=str(max(nums)), sum=str(sum(nums)))
        if present and spec.type in ("date", "datetime"):
            entry.update(min=min(present), max=max(present))
            freshness[spec.name] = max(present)
        if present and spec.type in ("str", "enum"):
            entry["top"] = Counter(present).most_common(3)
        fields[spec.name] = entry
    codes: dict[str, int] = defaultdict(int)
    for r in results:
        for i in r.issues:
            codes[i.code] += 1
    return {"row_count": total_rows, "fields": fields, "freshness": freshness, "issue_counts": dict(codes)}
