"""Reports Centre: decision and business reports exported as CSV, JSON or printable HTML.

Every number comes from a stored artifact or from the same queries the API serves. Reports compute nothing new.
Each report states:
* when it was generated;
* the data fingerprint;
* whether the data is synthetic.

CSV cells that a spreadsheet would read as a formula (starting with =, +, -, @, tab or carriage return) are prefixed
with an apostrophe.
"""

from __future__ import annotations

import csv
import html
import io
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.core.rbac import Permission


@dataclass(frozen=True)
class ReportSpec:
    key: str
    title: str
    description: str
    formats: tuple[str, ...]
    needs_decision: bool = False
    extra_permission: Permission | None = None


REPORTS = [
    ReportSpec("executive_summary", "Executive summary",
               "Reconciled KPIs, ledger checks, open exceptions and the decision pipeline", ("html", "json")),
    ReportSpec("decision_record", "Decision Assurance Record",
               "One decision: evidence, plan, stress test, approvals, execution, outcomes and integrity check",
               ("html", "json"), needs_decision=True),
    ReportSpec("decision_register", "Decision register", "Every decision with its status, spend and approvals",
               ("csv", "json")),
    ReportSpec("decision_actions", "Decision actions and execution",
               "One decision's ordered actions with what was executed and the deviation from plan", ("csv", "json"),
               needs_decision=True),
    ReportSpec("inventory_position", "Inventory position", "Latest stock snapshot per product, valued at cost",
               ("csv", "json")),
    ReportSpec("reconciliation_exceptions", "Reconciliation exceptions",
               "Exceptions from the latest reconciliation run", ("csv", "json"),
               extra_permission=Permission.FINANCE_READ),
    ReportSpec("trial_balance", "Trial balance", "Ledger account balances from the latest reconciliation run",
               ("csv", "json"), extra_permission=Permission.FINANCE_READ),
    ReportSpec("audit_trail", "Audit trail", "The latest 1,000 audit entries", ("csv", "json"),
               extra_permission=Permission.AUDIT_READ),
]
BY_KEY = {r.key: r for r in REPORTS}

_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(v: Any) -> Any:
    if isinstance(v, str) and v.startswith(_FORMULA):
        try:
            float(v)  # plain negative numbers stay numbers
            return v
        except ValueError:
            return "'" + v
    return v


def to_csv(columns: list[str], rows: list[dict], meta: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for k in ("report", "generated_at", "organization", "data_fingerprint", "data_label"):
        if meta.get(k) is not None:
            w.writerow([f"# {k}", safe_cell(str(meta[k]))])
    w.writerow(columns)
    for r in rows:
        w.writerow([safe_cell(_plain(r.get(c))) for c in columns])
    return buf.getvalue()


def _plain(v: Any) -> Any:
    if isinstance(v, (dict, list)):
        return json.dumps(v, default=str)
    return "" if v is None else v


def to_json(meta: dict, body: Any) -> str:
    return json.dumps({"meta": meta, "report": body}, indent=2, default=str)


def meta(spec: ReportSpec, org_name: str, fingerprint: str | None, synthetic: bool | None,
         label: str | None = None) -> dict:
    """``label`` (from ``datamix.report_label``) names the data mix; without it the flag alone decides."""
    return {"report": spec.title, "key": spec.key, "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "organization": org_name, "data_fingerprint": fingerprint,
            "data_label": label or (None if synthetic is None else ("SYNTHETIC" if synthetic else "OBSERVED_DATA")),
            "generator": "NexusIQ Reports Centre (no language model involved)"}


# ---------- HTML ----------

_CSS = """
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#0f172a;margin:32px auto;max-width:960px;
padding:0 16px;line-height:1.45}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px;border-bottom:1px solid #cbd5e1;padding-bottom:4px}
.meta{color:#475569;font-size:12px}.label{display:inline-block;border:1px solid #0f766e;color:#0f766e;border-radius:4px;
padding:0 6px;font-size:11px;font-weight:600;margin-right:4px}.bad{border-color:#b91c1c;color:#b91c1c}
table{border-collapse:collapse;width:100%;font-size:12px;margin:6px 0}th,td{border-bottom:1px solid #e2e8f0;
padding:4px 6px;text-align:left;vertical-align:top}th{background:#f1f5f9}td.n{text-align:right;
font-variant-numeric:tabular-nums}code{font-size:11px;word-break:break-all}ul{margin:4px 0 4px 18px;padding:0}
.note{background:#f8fafc;border-left:3px solid #94a3b8;padding:6px 10px;font-size:12px}
@media print{body{margin:0}h2{break-after:avoid}}
"""


def e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def money(v: Any, cur: str = "") -> str:
    if v is None:
        return "—"
    try:
        return f"{cur} {float(v):,.0f}".strip()
    except (TypeError, ValueError):
        return e(v)


def pct(v: Any) -> str:
    return "—" if v is None else f"{float(v) * 100:.1f} %"


def table(columns: list[tuple[str, str]], rows: list[dict], numeric: set[str] | None = None) -> str:
    numeric = numeric or set()
    head = "".join(f"<th>{e(label)}</th>" for _, label in columns)
    body = "".join("<tr>" + "".join(f"<td class='n'>{r.get(k, '')}</td>" if k in numeric else f"<td>{r.get(k, '')}</td>"
                                    for k, _ in columns) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def page(title: str, m: dict, sections: list[str]) -> str:
    label = m.get("data_label")
    lab = (f"<span class='label{' bad' if label in ('SYNTHETIC', 'REAL_SALES_REBUILT_FINANCE', 'MIXED_REAL_AND_SYNTHETIC') else ''}'>"
           f"{e(label)}</span>") if label else ""
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{e(title)}</title>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'><style>{_CSS}</style></head><body>"
            f"<h1>{e(title)}</h1><div class='meta'>{lab}{e(m['organization'])} · generated {e(m['generated_at'])}"
            f" · data fingerprint <code>{e((m.get('data_fingerprint') or '')[:16])}</code> · {e(m['generator'])}"
            f"</div>{''.join(sections)}</body></html>")


def _anchors_html(ver: dict) -> str:
    """The chain heads at export time. A kept copy lets a later reader see entries removed from the end of a trail,
    even if the anchor inside the database was moved back too."""
    a = ver.get("anchors")
    if not a:
        return ""
    parts = [f"{e(k)} trail: {v['count']} entr{'y' if v['count'] == 1 else 'ies'}, head "
             f"<code>{e(v['head'] or '—')}</code>" for k, v in a.items()]
    return ("<p class='meta'>Chain anchors at export: " + "; ".join(parts) + ". Keep this copy: a later export with "
            "fewer entries or a different head means the trail was cut.</p>")


def decision_html(view: dict, m: dict) -> str:
    """Printable Decision Assurance Record."""
    rec, ver = view["record"], view["verification"]
    cur = rec["data"].get("currency", "")
    plan = rec["plan"]
    s = []
    d = rec["decision"]
    s.append(f"<h2>Decision</h2><p><b>{e(view['ref'])}</b> — {e(d['title'])}<br>Status: <b>{e(view['status'])}</b>"
             f" · requested by {e(d['created_by']['name'])} on {e(d['created_at'][:19].replace('T', ' '))} UTC"
             f"{' · revision of ' + e(d['parent_id']) if d.get('parent_id') else ''}</p>"
             f"{'<p>' + e(d['rationale']) + '</p>' if d.get('rationale') else ''}")
    labels = "".join(f"<span class='label'>{e(k)}: {e(v)}</span>" for k, v in rec["labels"].items()
                     if v and k != "plan_note")
    s.append(f"<p>{labels}</p><p class='note'>{e(rec['labels'].get('plan_note'))}</p>")
    s.append("<h2>Integrity verification</h2>" + table(
        [("check", "Check"), ("ok", "Result"), ("detail", "Detail")],
        [{"check": e(c["check"]), "ok": "✔ pass" if c["passed"] else "✘ FAIL", "detail": e(c["detail"])}
         for c in ver["checks"]]) + f"<p class='meta'>Record SHA-256 <code>{e(view['record_hash'])}</code>. "
             f"{e(ver['data_note'])}.</p>" + _anchors_html(ver))
    s.append("<h2>Cited artifacts</h2>" + table(
        [("kind", "Artifact"), ("id", "Id"), ("hash", "SHA-256"), ("engine", "Engine")],
        [{"kind": e(a["kind"]), "id": f"<code>{e(a['id'])}</code>", "hash": f"<code>{e(a['content_hash'])}</code>",
          "engine": e(a.get("engine_version"))} for a in rec["artifacts"]]))
    ev = rec.get("evidence") or []
    s.append("<h2>Evidence readiness (C2)</h2>" + (table(
        [("sku", "Product"), ("status", "Readiness"), ("action", "Recommended"), ("np", "Not passed")],
        [{"sku": e(x["sku"]), "status": e(x["readiness_status"]), "action": e(x["recommended_action"]),
          "np": e(", ".join(f"{i['label']} ({i['status']})" for i in x["not_passed"]) or "—")} for x in ev])
        if ev else "<p>No evidence-readiness evaluation covers the products in this plan.</p>"))
    if rec.get("causal"):
        c = rec["causal"]
        s.append(f"<h2>Causal input (C3)</h2><p>Promotion analysis <code>{e(c['intervention_id'])}</code> on "
                 f"{e(c['target_sku'])}, labelled <span class='label'>{e(c['label'])}</span>.</p>")
    mt = plan["metrics"]
    s.append(f"<h2>Plan (C4): {e(plan['alternative'])}{' — modified' if plan['modified'] else ''}</h2>"
             f"<p>{e(plan['description'])}. Planner recommended <b>{e(plan['recommended_by_planner'])}</b>, "
             f"fallback <b>{e(plan['fallback_by_planner'])}</b>.</p>" + table(
                 [("k", "Metric"), ("v", "Predicted")],
                 [{"k": "Purchase spend", "v": money(mt["purchase_spend"], cur)},
                  {"k": "Contribution", "v": money(mt["contribution"], cur)},
                  {"k": "Fill rate", "v": pct(mt["fill_rate"])},
                  {"k": "Lowest cash", "v": money(mt["lowest_cash"], cur)},
                  {"k": "Cash floor", "v": money(mt["cash_floor"], cur)},
                  {"k": "Order lines", "v": e(mt["order_lines"])}], {"v"}))
    s.append("<h3>Constraint checks</h3>" + table(
        [("c", "Constraint"), ("ok", "Result"), ("d", "Detail")],
        [{"c": e(c["constraint"]), "ok": "✔" if c["passed"] else "✘", "d": e(c["detail"])} for c in plan["checks"]]))
    if plan["modifications"]:
        s.append("<h3>Modifications</h3>" + table(
            [("sku", "Product"), ("day", "Day"), ("before", "Before"), ("after", "After")],
            [{k: e(v) for k, v in m_.items()} for m_ in plan["modifications"]]))
    s.append("<h3>Actions</h3>" + table(
        [("seq", "#"), ("date", "Date"), ("action", "Action"), ("sku", "Product"), ("supplier", "Supplier"),
         ("qty", "Qty"), ("amount", "Amount"), ("why", "Rationale")],
        [{"seq": a["seq"], "date": e(a.get("date") or "—"), "action": e(a["action"]), "sku": e(a.get("sku")),
          "supplier": e(a.get("supplier")), "qty": e(a.get("qty")), "amount": money(a.get("amount"), cur),
          "why": e(a.get("rationale"))} for a in plan["actions"]], {"qty", "amount"}))
    st = rec.get("stress")
    if st:
        s.append(f"<h2>Stress test <span class='label'>{e(st['label'])}</span></h2>"
                 f"<p>{e(st['runs'])} runs per scenario, seed {e(st['seed'])}.</p>" + table(
                     [("n", "Scenario"), ("fill", "Fill rate"), ("p", "Contribution (mean)"),
                      ("p05", "5th pct"), ("low", "Lowest cash (worst)"), ("b", "Runs below reserve"),
                      ("rf", "Fill with replanning")],
                     [{"n": e(r["name"]), "fill": pct(r["fill_rate"]), "p": money(r["profit_mean"], cur),
                       "p05": money(r["profit_p05"], cur), "low": money(r["lowest_cash_worst"], cur),
                       "b": pct(r["runs_with_breach"]), "rf": pct(r["replanned_fill_rate"])}
                      for r in st["scenarios"]], {"fill", "p", "p05", "low", "b", "rf"}))
    else:
        s.append("<h2>Stress test</h2><p>The decided alternative was not stress-tested.</p>")
    s.append("<h2>Approval trail (append-only, hash-chained)</h2>" + table(
        [("seq", "#"), ("at", "When (UTC)"), ("action", "Action"), ("who", "By"), ("comment", "Comment"),
         ("ack", "Warnings acknowledged"), ("h", "Entry hash")],
        [{"seq": a["seq"], "at": e(str(a["created_at"])[:19].replace("T", " ")), "action": e(a["action"]),
          "who": e(f"{a.get('actor_name') or ''} ({a.get('actor_role')})"), "comment": e(a.get("comment")),
          "ack": e(", ".join(g["gate"] for g in a["gates"] if g["severity"] == "warning" and not g["passed"]) or "—"),
          "h": f"<code>{e(a['entry_hash'][:16])}…</code>"} for a in view["approvals"]]))
    evs = view["execution_events"]
    s.append("<h2>Execution (append-only, hash-chained)</h2>" + (table(
        [("seq", "#"), ("date", "Date"), ("type", "Event"), ("act", "Action"), ("sku", "Product"), ("qty", "Qty"),
         ("amount", "Amount"), ("dev", "Deviation"), ("note", "Note")],
        [{"seq": x["seq"], "date": e(x["event_date"]), "type": e(x["event_type"]), "act": e(x.get("action_seq")),
          "sku": e(x.get("sku")), "qty": e(x.get("quantity")), "amount": money(x.get("amount"), cur),
          "dev": e(_dev(x["deviation"])), "note": e(x.get("note"))} for x in evs], {"qty", "amount"})
        if evs else "<p>No execution events recorded.</p>"))
    outs = [o for o in view["outcomes"] if o["status"] == "succeeded"]
    if outs:
        rows = []
        for o in outs:
            r = o["result"]
            rows.append({"kind": f"<span class='label'>{e(r['label'])}</span>", "verdict": e(o["verdict"]),
                         "at": e(str(o["created_at"])[:19].replace("T", " ")), "detail": e(_outcome_line(r, cur))})
        s.append("<h2>Outcome evaluations</h2>" + table(
            [("kind", "Kind"), ("verdict", "Verdict"), ("at", "When (UTC)"), ("detail", "Summary")], rows))
    s.append("<h2>Assumptions, warnings and caveats</h2><ul>"
             + "".join(f"<li>{e(x)}</li>" for x in rec["assumptions"]) + "</ul>"
             + ("<ul>" + "".join(f"<li>⚠ {e(x)}</li>" for x in rec["warnings"]) + "</ul>" if rec["warnings"] else "")
             + "<div class='note'><ul>" + "".join(f"<li>{e(x)}</li>" for x in rec["caveats"]) + "</ul></div>")
    return page(f"Decision Assurance Record {view['ref']}", m, s)


def _dev(d: dict) -> str:
    if not d:
        return ""
    if d.get("skipped"):
        return "skipped"
    parts = []
    if d.get("days_late"):
        n = d["days_late"]
        parts.append(f"{abs(n)} days {'late' if n > 0 else 'early'}")
    if d.get("qty_diff"):
        q = d["qty_diff"]
        parts.append(f"qty {abs(q):g} {'over' if q > 0 else 'under'}")
    if d.get("amount_diff"):
        a = d["amount_diff"]
        parts.append(f"amount {abs(a):,.0f} {'over' if a > 0 else 'under'}")
    return ", ".join(parts) or "as planned"


def _outcome_line(r: dict, cur: str) -> str:
    if r["kind"] == "SIMULATED":
        return (f"{r['scenario']['name']}, {r['runs']} runs: contribution {money(r['realised']['profit'], cur)} vs "
                f"predicted {money(r['predicted']['profit'], cur)}; fill {pct(r['realised']['fill_rate'])} vs "
                f"{pct(r['predicted']['fill_rate'])}; vs baseline {money(r['vs_baseline']['profit']['mean'], cur)}")
    if r["verdict"] == "NO_OBSERVATIONS":
        return r["message"]
    w = next((x for x in r["waterfalls"] if x["metric"] == "cash"), None)
    cov = f"{r['observed_days']} of {r['window']['horizon_days']} days observed"
    if w:
        return (f"{cov}; cash on {w['date']}: predicted {money(w['predicted'], cur)}, observed "
                f"{money(w['observed'], cur)} (execution {money(w['execution_effect'], cur)}, demand "
                f"{money(w['demand_effect'], cur)}, unexplained {money(w['unexplained'], cur)})")
    return cov


def executive_html(body: dict, m: dict) -> str:
    s = []
    k = body.get("kpis")
    if k and k.get("available"):
        kp = k["kpis"] or {}
        rows = [{"k": e(name.replace("_", " ")), "v": e(kp.get(name))} for name in
                ("revenue", "cogs", "gross_profit", "gross_margin_pct", "cash", "receivables", "inventory_value",
                 "payables", "working_capital") if name in kp]
        s.append(f"<h2>Reconciled KPIs</h2><p class='meta'>Period {e(k.get('period_start'))} to "
                 f"{e(k.get('period_end'))}; ledger balanced: {e(k.get('ledger_balanced'))}"
                 f"{'; STALE — data changed since the run' if k.get('stale') else ''}</p>"
                 + table([("k", "KPI"), ("v", "Value")], rows, {"v"}))
        ex = k.get("exceptions") or {}
        if ex:
            s.append("<h2>Reconciliation exceptions</h2>" + table(
                [("k", "Group"), ("v", "Count")], [{"k": e(a), "v": e(b if not isinstance(b, dict) else
                                                                    json.dumps(b))} for a, b in ex.items()]))
    else:
        s.append("<h2>Reconciled KPIs</h2><p>No reconciliation run yet.</p>")
    dec = body["decisions"]
    s.append("<h2>Decision pipeline</h2>" + table(
        [("k", "Status"), ("v", "Decisions")], [{"k": e(a.replace("_", " ")), "v": b} for a, b in dec["by_status"].items()],
        {"v"}))
    if dec["recent"]:
        s.append(table([("ref", "Decision"), ("title", "Title"), ("status", "Status"), ("spend", "Purchase spend")],
                       [{"ref": e(x["ref"]), "title": e(x["title"]), "status": e(x["status"]),
                         "spend": money(x["purchase_spend"])} for x in dec["recent"]], {"spend"}))
    return page("Executive summary", m, s)
