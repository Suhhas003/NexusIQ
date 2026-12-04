"""Approval gates: what must hold before a decision can be approved.

* **Hard** gates block approval:
  * the record verifies;
  * the decided orders pass every constraint;
  * the data has not changed since the plan;
  * no cited evidence evaluation is INSUFFICIENT;
  * the approver is not the requester while another approver exists (four-eyes).
* **Warning** gates need an explicit acknowledgement from the approver. The acknowledgement is stored with the
  approval.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import Permission, has_permission
from app.models import Decision, Membership, User


def _gate(key: str, severity: str, passed: bool, detail: str) -> dict:
    return {"gate": key, "severity": severity, "passed": passed, "detail": detail}


def other_approvers(db: Session, d: Decision, user_id) -> int:
    rows = db.scalars(select(Membership).where(Membership.organization_id == d.organization_id)).all()
    return sum(1 for m in rows if m.user_id != user_id and has_permission(m.role, Permission.DECISION_APPROVE))


def evaluate(db: Session, d: Decision, approver: User, verification: dict) -> list[dict]:
    rec = d.record
    plan = rec["plan"]
    out = [
        _gate("record_integrity", "hard", verification["intact"],
              "Record, cited artifacts and trails verify" if verification["intact"] else
              "; ".join(c["detail"] for c in verification["checks"] if not c["passed"])),
        _gate("plan_feasible", "hard", plan["feasible"],
              "The decided orders pass every constraint check" if plan["feasible"] else
              "Failed: " + ", ".join(c["constraint"] for c in plan["checks"] if not c["passed"])),
        _gate("data_current", "hard", verification["data_current"],
              "The data has not changed since the plan was made" if verification["data_current"] else
              "The organization's data changed after the plan was made; re-run the plan and create a new decision"),
    ]
    ev = rec.get("evidence") or []
    insufficient = [e["sku"] for e in ev if e["readiness_status"] == "INSUFFICIENT"]
    conditional = [e["sku"] for e in ev if e["readiness_status"] == "CONDITIONAL"]
    if not ev:
        out.append(_gate("evidence_readiness", "warning", False,
                         "No evidence-readiness evaluation covers the products in this plan"))
    elif insufficient:
        out.append(_gate("evidence_readiness", "hard", False,
                         f"Evidence is INSUFFICIENT for {', '.join(insufficient)}; supply the missing items first"))
    elif conditional:
        out.append(_gate("evidence_readiness", "warning", False,
                         f"Evidence is CONDITIONAL for {', '.join(conditional)}; proceed only with its caveats"))
    else:
        out.append(_gate("evidence_readiness", "hard", True, f"Evidence READY for {len(ev)} product(s)"))
    old = [e["sku"] for e in ev if not e["same_data_as_plan"]]
    if old:
        out.append(_gate("evidence_current", "warning", False,
                         f"The evidence for {', '.join(old)} was evaluated on different data than the plan"))

    stress = rec.get("stress")
    if stress is None:
        out.append(_gate("stress_tested", "warning", False, "The decided alternative has not been stress-tested"))
    else:
        bad = [s["scenario"] for s in stress["scenarios"] if s["runs_with_breach"] > 0]
        out.append(_gate("stress_tested", "warning" if bad else "hard", not bad,
                         f"Cash reserve breached in simulated runs of: {', '.join(bad)}" if bad else
                         f"No simulated run of {len(stress['scenarios'])} scenario(s) breached the cash reserve"))
    if plan["modified"]:
        out.append(_gate("modified_orders", "warning", False,
                         f"{len(plan['modifications'])} order line(s) differ from the optimiser's plan"))
    if rec["data"]["is_synthetic"]:
        out.append(_gate("synthetic_data", "warning", False, "The decision rests on synthetic demo data"))

    same = d.created_by is not None and d.created_by == approver.id
    if same and other_approvers(db, d, approver.id) > 0:
        out.append(_gate("separation_of_duties", "hard", False,
                         "The requester cannot approve their own decision while another approver exists"))
    elif same:
        out.append(_gate("separation_of_duties", "warning", False,
                         "Self-approval: the requester is the organization's only approver"))
    else:
        out.append(_gate("separation_of_duties", "hard", True, "Approver differs from the requester"))
    return out


def summary(gates: list[dict]) -> dict:
    blocking = [g for g in gates if g["severity"] == "hard" and not g["passed"]]
    warnings = [g for g in gates if g["severity"] == "warning" and not g["passed"]]
    return {"can_approve": not blocking, "blocking": [g["gate"] for g in blocking],
            "warnings": [g["gate"] for g in warnings], "needs_acknowledgement": bool(warnings)}
