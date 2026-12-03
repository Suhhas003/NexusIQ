"""Safe CSV/XLSX parsing. Every cell is read as a string so the original value is preserved exactly."""

import csv
import hashlib
import io
import re
from dataclasses import dataclass

from openpyxl import load_workbook

MAX_ROWS = 200_000
MAX_COLUMNS = 200
XLSX_MAGIC = b"PK\x03\x04"


class ParseError(ValueError):
    pass


@dataclass
class ParsedFile:
    columns: list[str]
    rows: list[dict[str, str]]
    sha256: str
    size: int
    file_type: str
    encoding: str | None = None
    sheet: str | None = None


def normalize_header(h: str) -> str:
    h = h.strip().lower()
    h = re.sub(r"[^a-z0-9:]+", "_", h)
    return h.strip("_")


def _check_columns(columns: list[str]) -> list[str]:
    cols = [c.strip() for c in columns]
    if not cols or all(not c for c in cols):
        raise ParseError("The file has no header row")
    if len(cols) > MAX_COLUMNS:
        raise ParseError(f"Too many columns ({len(cols)} > {MAX_COLUMNS})")
    blanks = [i + 1 for i, c in enumerate(cols) if not c]
    if blanks:
        raise ParseError(f"Blank column header(s) at position(s) {blanks}")
    seen: dict[str, int] = {}
    for c in cols:
        seen[c.lower()] = seen.get(c.lower(), 0) + 1
    dups = sorted(c for c, n in seen.items() if n > 1)
    if dups:
        raise ParseError(f"Duplicate column header(s): {', '.join(dups)}")
    return cols


def _parse_csv(content: bytes) -> tuple[list[str], list[dict[str, str]], str]:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = content.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - cp1252 decodes almost anything
        raise ParseError("Could not decode the CSV file (expected UTF-8)")
    if "\x00" in text:
        raise ParseError("The file contains binary data; upload a CSV or XLSX file")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    try:
        header = next(reader)
    except StopIteration:
        raise ParseError("The file is empty") from None
    cols = _check_columns(header)
    rows: list[dict[str, str]] = []
    for i, rec in enumerate(reader, start=1):
        if not any(cell.strip() for cell in rec):
            continue  # skip fully blank lines
        if len(rec) > len(cols) and any(cell.strip() for cell in rec[len(cols):]):
            raise ParseError(f"Row {i} has more values ({len(rec)}) than there are columns ({len(cols)})")
        rec = (rec + [""] * len(cols))[: len(cols)]
        rows.append({c: v.strip() for c, v in zip(cols, rec, strict=True)})
        if len(rows) > MAX_ROWS:
            raise ParseError(f"Too many rows (limit {MAX_ROWS})")
    return cols, rows, enc


def _cell_to_str(v) -> str:
    if v is None:
        return ""
    if hasattr(v, "isoformat"):
        s = v.isoformat()
        return s.replace("T00:00:00", "") if "T" in s else s
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _parse_xlsx(content: bytes) -> tuple[list[str], list[dict[str, str]], str]:
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # corrupt / not a workbook
        raise ParseError(f"Could not open the Excel workbook: {type(exc).__name__}") from None
    try:
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        try:
            header = [_cell_to_str(v) for v in next(it)]
        except StopIteration:
            raise ParseError("The workbook's first sheet is empty") from None
        while header and not header[-1]:
            header.pop()
        cols = _check_columns(header)
        rows: list[dict[str, str]] = []
        for rec in it:
            vals = [_cell_to_str(v) for v in rec]
            if not any(vals):
                continue
            vals = (vals + [""] * len(cols))[: len(cols)]
            rows.append(dict(zip(cols, vals, strict=True)))
            if len(rows) > MAX_ROWS:
                raise ParseError(f"Too many rows (limit {MAX_ROWS})")
        return cols, rows, ws.title
    finally:
        wb.close()


def parse_file(filename: str, content: bytes) -> ParsedFile:
    if not content:
        raise ParseError("The file is empty")
    name = filename.lower()
    sha = hashlib.sha256(content).hexdigest()
    if name.endswith(".xlsx"):
        if not content.startswith(XLSX_MAGIC):
            raise ParseError("The file has an .xlsx extension but is not an Excel workbook")
        cols, rows, sheet = _parse_xlsx(content)
        return ParsedFile(cols, rows, sha, len(content), "xlsx", sheet=sheet)
    if name.endswith(".csv"):
        cols, rows, enc = _parse_csv(content)
        return ParsedFile(cols, rows, sha, len(content), "csv", encoding=enc)
    raise ParseError("Unsupported file type; upload .csv or .xlsx")
