"""Column mapping: suggest which source column feeds each template field, and check a mapping."""

from app.services.ingestion.parsing import normalize_header
from app.services.ingestion.templates import Template


def suggest_mapping(template: Template, columns: list[str]) -> dict[str, str]:
    """Exact (normalized) name match first, then declared synonyms. Each source column is used at most once."""
    by_norm = {normalize_header(c): c for c in columns}
    used: set[str] = set()
    mapping: dict[str, str] = {}
    for spec in template.fields:
        for candidate in (spec.name, *spec.synonyms):
            col = by_norm.get(normalize_header(candidate))
            if col and col not in used:
                mapping[spec.name] = col
                used.add(col)
                break
    return mapping


def check_mapping(template: Template, columns: list[str], mapping: dict[str, str]) -> list[str]:
    """Return human-readable problems; empty list means the mapping is usable."""
    problems: list[str] = []
    fields = {f.name for f in template.fields}
    for target, source in mapping.items():
        if target not in fields:
            problems.append(f"'{target}' is not a field of template '{template.kind}'")
        if source not in columns:
            problems.append(f"Source column '{source}' (for '{target}') is not in the file")
    sources = [s for s in mapping.values()]
    dup = {s for s in sources if sources.count(s) > 1}
    if dup:
        problems.append(f"Source column(s) mapped more than once: {', '.join(sorted(dup))}")
    missing = [f for f in template.required_fields if f not in mapping]
    if missing:
        problems.append(f"Required field(s) not mapped: {', '.join(missing)}")
    return problems
