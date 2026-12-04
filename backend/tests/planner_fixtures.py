"""Small hand-built planning problems (no database) for the C4 tests."""

from datetime import date

from app.services.planner.problem import Item, Problem, Settings, Supplier, assumptions


def item(sku="A", *, demand=10.0, on_hand=20.0, lead=3, terms=7, price=100.0, cost=60.0, supplier="S1", H=21,
         pipeline=None) -> Item:
    return Item(sku=sku, name=sku, price=[price] * H, cost=cost, on_hand=on_hand, demand=[demand] * H,
                supplier=supplier, lead=lead, terms=terms, pipeline=pipeline or [])


def problem(items=None, *, H=21, cash0=100_000.0, min_cash=50_000.0, flows=None, lag=5, caps=None) -> Problem:
    items = items or [item(H=H)]
    sups = {it.supplier: Supplier(it.supplier, (caps or {}).get(it.supplier)) for it in items}
    p = Problem(start=date(2027, 1, 1), horizon=H, items=items, suppliers=sups, cash0=cash0, min_cash=min_cash,
                flows=flows or {}, collect_lag=lag, sources={"collect_lag": "test"})
    p.assumptions = assumptions(p)
    return p


def settings(**kw) -> Settings:
    return Settings(**kw)
