"""Execution events against a decision's actions, their deviation from plan, and the orders as executed."""

from __future__ import annotations

from datetime import date

from app.core.errors import AppError

EVENT_TYPES = {
    "order_placed": "place_purchase_order",
    "order_received": "place_purchase_order",
    "payment_made": "pay_supplier",
    "action_skipped": None,  # any action
    "note": None,  # no action
}


def _action(record: dict, seq: int | None) -> dict | None:
    if seq is None:
        return None
    return next((a for a in record["plan"]["actions"] if a["seq"] == seq), None)


def validate(record: dict, events: list, event_type: str, action_seq: int | None, event_date: date,
             quantity: float | None) -> dict | None:
    """The action the event refers to, after checking the event fits it."""
    if event_type not in EVENT_TYPES:
        raise AppError(422, "unknown_event_type", f"Unknown event type '{event_type}'",
                       {"supported": sorted(EVENT_TYPES)})
    if event_type == "note":
        return None
    act = _action(record, action_seq)
    if act is None:
        raise AppError(422, "unknown_action", f"The decision has no action {action_seq}")
    want = EVENT_TYPES[event_type]
    if want and act["action"] != want:
        raise AppError(422, "event_action_mismatch", f"'{event_type}' applies to {want} actions, not {act['action']}")
    if event_type == "action_skipped" and act["action"] in ("accept_shortfall", "no_order"):
        raise AppError(422, "event_action_mismatch", "Only orders and payments can be skipped")
    start = date.fromisoformat(record["data"]["plan_start"])
    if event_date < start:
        raise AppError(422, "before_plan_start", f"The event date is before the plan start ({start.isoformat()})")
    mine = [e for e in events if e.action_seq == action_seq]
    if any(e.event_type == "action_skipped" for e in mine):
        raise AppError(409, "action_skipped", f"Action {action_seq} was recorded as skipped")
    if event_type in ("order_placed", "action_skipped", "payment_made") and any(
            e.event_type == event_type for e in mine):
        raise AppError(409, "duplicate_event", f"Action {action_seq} already has a '{event_type}' event")
    if event_type == "action_skipped" and mine:
        raise AppError(409, "action_started", f"Action {action_seq} already has execution events")
    if event_type == "order_received" and not any(e.event_type == "order_placed" for e in mine):
        raise AppError(409, "not_placed", f"Record the order for action {action_seq} as placed first")
    if quantity is not None and quantity < 0:
        raise AppError(422, "invalid_quantity", "Quantity cannot be negative")
    return act


def deviation(act: dict | None, event_type: str, event_date: date, quantity: float | None,
              amount: float | None, received_before: float = 0.0) -> dict:
    """How the event differs from the planned action (days late, quantity and amount differences)."""
    if act is None:
        return {}
    if event_type == "action_skipped":
        return {"skipped": True, "planned_qty": act.get("qty"), "planned_amount": act.get("amount")}
    planned_date = act["arrival_date"] if event_type == "order_received" else act["date"]
    out = {"planned_date": planned_date,
           "days_late": (event_date - date.fromisoformat(planned_date)).days if planned_date else None}
    if quantity is not None and act.get("qty") is not None:
        got = quantity + (received_before if event_type == "order_received" else 0.0)
        out.update(planned_qty=act["qty"], qty_diff=round(got - act["qty"], 4))
    if amount is not None and act.get("amount") is not None:
        out.update(planned_amount=act["amount"], amount_diff=round(amount - act["amount"], 2))
    return out


def executed_orders(record: dict, events: list, leads: dict[str, int]) -> dict:
    """The decision's orders as executed so far, for replay.

    For each planned purchase order:
    * skipped orders are dropped;
    * a placed order uses its actual date and quantity;
    * a received order sets the simulator's delivery delay and delivered share.

    An order with no events is assumed to go ahead as planned, and the result says so.
    """
    start = date.fromisoformat(record["data"]["plan_start"])
    orders, delay, share, status = [], {}, {}, []
    for a in record["plan"]["actions"]:
        if a["action"] != "place_purchase_order":
            continue
        mine = [e for e in events if e.action_seq == a["seq"]]
        if any(e.event_type == "action_skipped" for e in mine):
            status.append({"seq": a["seq"], "sku": a["sku"], "status": "skipped"})
            continue
        placed = next((e for e in mine if e.event_type == "order_placed"), None)
        day = (placed.event_date - start).days if placed else a["day"]
        qty = placed.quantity if placed and placed.quantity is not None else a["qty"]
        recs = [e for e in mine if e.event_type == "order_received"]
        st = "placed" if placed else "assumed_as_planned"
        if recs and qty > 0:
            got = sum(e.quantity or 0 for e in recs)
            last = max(e.event_date for e in recs)
            delay[(a["sku"], day)] = (last - start).days - (day + leads[a["sku"]])
            share[(a["sku"], day)] = min(got / qty, 1.0)
            st = "received"
        orders.append({"sku": a["sku"], "day": day, "qty": qty})
        status.append({"seq": a["seq"], "sku": a["sku"], "status": st, "day": day, "qty": qty,
                       "delivery_delay": delay.get((a["sku"], day)), "delivered_share": share.get((a["sku"], day))})
    return {"orders": orders, "po_delay": delay, "po_share": share, "status": status,
            "events_recorded": len(events)}
