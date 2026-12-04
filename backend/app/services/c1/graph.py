"""Typed business-object dependency graph (C1) built with NetworkX.

Nodes are business objects identified as "<type>:<key>" (e.g. "supplier:SUP-01", "product:SKU-A"). Edges point
in the direction an effect propagates, so a downstream traversal answers "what is affected if this changes?".

| Edge type | From -> To | Meaning |
|---|---|---|
| supplies | supplier -> purchase_order | the PO is placed with this supplier |
| orders | purchase_order -> product | the PO buys this SKU |
| received | purchase_order -> goods_receipt | goods received against the PO |
| stocks | goods_receipt -> product | the receipt adds to this SKU's stock |
| consumed | product -> fulfilment | a shipment draws down this SKU's stock |
| places | customer -> sales_order | the customer placed the order |
| fulfilled | sales_order -> fulfilment | the shipment fulfils the order |
| invoiced | purchase_order / sales_order -> invoice | invoice billed for the order |
| paid | invoice -> payment | payment settles the invoice |
| posted_to | invoice / payment -> account | ledger account affected (AP, AR, cash) |
| depends_on | product -> product | substitute / complement demand relationship (attribute `relation`) |

Unmatched references are kept as nodes flagged `missing=True`, so gaps are visible in the graph.
"""

from collections import Counter, deque
from decimal import Decimal

import networkx as nx

from app.services.c1.state import ZERO, State, money

ACCOUNT_NODES = {"1000": "Cash and bank", "1100": "Accounts receivable", "2000": "Accounts payable"}


def nid(kind: str, key: str) -> str:
    return f"{kind}:{key}"


def build_graph(s: State) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()

    def node(kind: str, key: str, **attrs) -> str:
        n = nid(kind, key)
        if n not in g:
            g.add_node(n, type=kind, key=key, label=attrs.pop("label", key), missing=False, **attrs)
        else:
            g.nodes[n].update(attrs)
        return n

    def ref(kind: str, key: str) -> str:
        """Reference to an object that may not exist in the master data."""
        n = nid(kind, key)
        if n not in g:
            g.add_node(n, type=kind, key=key, label=key, missing=True)
        return n

    for sup in s.suppliers:
        node("supplier", sup.code, label=sup.name)
    for c in s.customers:
        node("customer", c.code, label=c.name)
    for p in s.products:
        node("product", p.sku, label=p.name)
    for code, name in ACCOUNT_NODES.items():
        node("account", code, label=name)
    for p in s.products:
        if p.substitute_sku:
            g.add_edge(nid("product", p.sku), ref("product", p.substitute_sku), type="depends_on", relation="substitute")
        if p.complement_sku:
            g.add_edge(nid("product", p.sku), ref("product", p.complement_sku), type="depends_on", relation="complement")

    for po in s.purchase_orders:
        n = node("purchase_order", po.po_number, date=po.order_date.isoformat())
        g.add_edge(ref("supplier", po.supplier_code), n, type="supplies")
    for ln in s.po_lines:
        g.add_edge(ref("purchase_order", ln.po_number), ref("product", ln.sku), type="orders",
                   quantity=str(ln.ordered_qty), value=str(money(ln.ordered_qty * ln.unit_cost)))
    for r in s.receipts:
        n = node("goods_receipt", r.receipt_number, date=s.local_date(r.received_at).isoformat())
        if not g.has_edge(ref("purchase_order", r.po_number), n):
            g.add_edge(nid("purchase_order", r.po_number), n, type="received")
        g.add_edge(n, ref("product", r.sku), type="stocks", quantity=str(r.received_qty))

    for so in s.sales_orders:
        n = node("sales_order", so.so_number, date=so.order_date.isoformat())
        g.add_edge(ref("customer", so.customer_code), n, type="places")
    for f in s.fulfilments:
        n = node("fulfilment", f.shipment_number, date=s.local_date(f.shipped_at).isoformat())
        if not g.has_edge(ref("sales_order", f.so_number), n):
            g.add_edge(nid("sales_order", f.so_number), n, type="fulfilled")
        g.add_edge(ref("product", f.sku), n, type="consumed", quantity=str(f.fulfilled_qty))

    for i in s.invoices:
        n = node("invoice", i.invoice_number, invoice_type=i.invoice_type, amount=str(i.amount),
                 due_date=i.due_date.isoformat(), counterparty=i.counterparty_code)
        order_kind = "purchase_order" if i.invoice_type == "AP" else "sales_order"
        g.add_edge(ref(order_kind, i.reference_number), n, type="invoiced")
        g.add_edge(n, nid("account", "2000" if i.invoice_type == "AP" else "1100"), type="posted_to")
    for p in s.payments:
        n = node("payment", p.payment_number, amount=str(p.amount), direction=p.direction,
                 date=p.payment_date.isoformat())
        g.add_edge(ref("invoice", p.invoice_number), n, type="paid")
        g.add_edge(n, nid("account", "1000"), type="posted_to")
    return g


def summary(g: nx.MultiDiGraph) -> dict:
    return {
        "nodes": g.number_of_nodes(), "edges": g.number_of_edges(),
        "node_types": dict(sorted(Counter(d["type"] for _, d in g.nodes(data=True)).items())),
        "edge_types": dict(sorted(Counter(d["type"] for *_, d in g.edges(data=True)).items())),
        "missing_nodes": sorted(n for n, d in g.nodes(data=True) if d.get("missing")),
    }


def _node_out(g: nx.MultiDiGraph, n: str, depth: int | None = None) -> dict:
    d = g.nodes[n]
    out = {"id": n, **{k: v for k, v in d.items()}}
    if depth is not None:
        out["depth"] = depth
    return out


def neighborhood(g: nx.MultiDiGraph, center: str, depth: int = 1, limit: int = 150) -> dict:
    """Undirected neighbourhood for visualisation; truncated deterministically at `limit` nodes."""
    if center not in g:
        raise KeyError(center)
    seen = {center: 0}
    q = deque([center])
    truncated = False
    while q:
        n = q.popleft()
        if seen[n] >= depth:
            continue
        for m in sorted(set(g.successors(n)) | set(g.predecessors(n))):
            if m in seen:
                continue
            if len(seen) >= limit:
                truncated = True
                break
            seen[m] = seen[n] + 1
            q.append(m)
    edges = [{"source": u, "target": v, "type": d["type"], **({"relation": d["relation"]} if "relation" in d else {})}
             for u, v, d in g.edges(data=True) if u in seen and v in seen]
    return {"center": center, "depth": depth, "truncated": truncated,
            "nodes": [_node_out(g, n, k) for n, k in sorted(seen.items(), key=lambda x: (x[1], x[0]))],
            "edges": edges}


# Edges followed when tracing impact. Shipments do not propagate further into other products, and accounts are
# terminal, so a trace from one supplier does not flood every sales order in the business.
_IMPACT_STOP_TYPES = {"account"}


def impact(g: nx.MultiDiGraph, start: str, max_depth: int = 4) -> dict:
    """Downstream objects reachable from `start` along typed edges, with exposure totals."""
    if start not in g:
        raise KeyError(start)
    seen = {start: 0}
    paths: dict = {start: []}
    q = deque([start])
    while q:
        n = q.popleft()
        if seen[n] >= max_depth or (n != start and g.nodes[n]["type"] in _IMPACT_STOP_TYPES):
            continue
        for _, m, d in sorted(g.out_edges(n, data=True), key=lambda x: x[1]):
            if m not in seen:
                seen[m] = seen[n] + 1
                paths[m] = paths[n] + [d["type"]]
                q.append(m)
    reached = [m for m in seen if m != start]
    by_type: dict = {}
    for m in reached:
        by_type.setdefault(g.nodes[m]["type"], []).append(m)
    open_ap = ZERO
    open_ar = ZERO
    for m in by_type.get("invoice", []):
        d = g.nodes[m]
        if d.get("missing"):
            continue
        paid = sum((Decimal(g.nodes[p]["amount"]) for p in g.successors(m) if g.nodes[p]["type"] == "payment"
                    and not g.nodes[p].get("missing")), ZERO)
        outstanding = Decimal(d["amount"]) - paid
        if d.get("invoice_type") == "AP":
            open_ap += outstanding
        else:
            open_ar += outstanding
    return {
        "start": _node_out(g, start), "max_depth": max_depth, "reached": len(reached),
        "by_type": {k: {"count": len(v), "examples": sorted(v)[:10]} for k, v in sorted(by_type.items())},
        "affected_products": sorted(g.nodes[m]["key"] for m in by_type.get("product", [])),
        "exposure": {"open_payables": str(money(open_ap)), "open_receivables": str(money(open_ar))},
        "paths": {m: paths[m] for m in sorted(reached)[:50]},
    }
