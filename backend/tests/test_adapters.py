"""Public-dataset adapters: mapping rules on small hand-built extracts, and every emitted file validated by the real
ingestion parser and validator with zero rejected rows and zero unmatched references."""

import io
import json
from collections import Counter

import pandas as pd
import pytest

from app.services.adapters import bpi2019, m5, olist, online_retail
from app.services.adapters.common import PART_MAX_ROWS, to_csv_parts, write_output
from app.services.ingestion.mapping import suggest_mapping
from app.services.ingestion.parsing import parse_file
from app.services.ingestion.templates import TEMPLATES
from app.services.ingestion.validation import validate_rows

KEY_FIELD = {"suppliers": "supplier_code", "customers": "customer_code", "products": "sku",
             "purchase_orders": "po_number", "sales_orders": "so_number", "invoices": "invoice_number"}


def ingest_all(conv, currency, tz):
    """Run each file through parse -> suggested mapping -> validation, in upload order, like the real pipeline."""
    known: dict[str, set] = {}
    inv_types: dict[str, str] = {}
    issues = Counter()
    for kind in ["customers", "products", "sales_orders", "fulfilments", "invoices", "payments", "event_log"]:
        if kind not in conv.files:
            continue
        cols, rows = conv.files[kind]
        t = TEMPLATES[kind]
        for part in to_csv_parts(rows, cols):
            pf = parse_file(f"{kind}.csv", part)
            mapping = suggest_mapping(t, pf.columns)
            assert set(mapping.values()) == set(cols), f"{kind}: every emitted column maps to a template field"
            res = validate_rows(t, pf.rows, mapping, org_currency=currency or "INR", org_timezone=tz,
                                known_keys=known, reference_types={"invoice_type": inv_types})
            for rr in res.rows:
                for i in rr.issues:
                    issues[(kind, i.code)] += 1
            assert res.rejected == 0, f"{kind}: {[(k, v) for k, v in issues.items() if k[0] == kind]}"
            if kind in KEY_FIELD:
                known.setdefault(kind, set()).update(rr.normalized[KEY_FIELD[kind]] for rr in res.rows)
            if kind == "invoices":
                inv_types.update({rr.normalized["invoice_number"]: rr.normalized["invoice_type"] for rr in res.rows})
    return issues


# ---------- Olist ----------

def olist_frames():
    orders = pd.DataFrame([
        ["o1", "c1", "delivered", "2017-10-02 10:56:33", "2017-10-02 11:07:15", "2017-10-04 19:55:00",
         "2017-10-10 21:25:13", "2017-10-18 00:00:00"],
        ["o2", "c2", "shipped", "2017-11-05 09:00:00", "2017-11-05 10:00:00", "2017-11-07 12:00:00", None,
         "2017-11-20 00:00:00"],
        ["o3", "c3", "canceled", "2017-11-06 09:00:00", None, None, None, "2017-11-20 00:00:00"],
        ["o4", "c4", "processing", "2017-12-01 08:00:00", None, None, None, "2017-12-20 00:00:00"],
    ], columns=["order_id", "customer_id", "order_status", "order_purchase_timestamp", "order_approved_at",
                "order_delivered_carrier_date", "order_delivered_customer_date", "order_estimated_delivery_date"])
    items = pd.DataFrame([
        ["o1", "1", "p1", "s1", "x", "58.90", "13.29"], ["o1", "2", "p1", "s1", "x", "58.90", "0.00"],
        ["o2", "1", "p2", "s2", "x", "100.00", "10.00"], ["o3", "1", "p2", "s2", "x", "100.00", "5.00"],
        ["o4", "1", "p2", "s2", "x", "90.00", "0.00"],
    ], columns=["order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date", "price",
                "freight_value"])
    payments = pd.DataFrame([["o1", "1", "credit_card", "1", "100.00"], ["o1", "2", "voucher", "1", "31.09"],
                             ["o2", "1", "boleto", "1", "110.00"], ["o2", "2", "voucher", "1", "0.00"],
                             ["o4", "1", "boleto", "1", "90.00"]],
                            columns=["order_id", "payment_sequential", "payment_type", "payment_installments",
                                     "payment_value"])
    products = pd.DataFrame([["p1", "perfumaria"], ["p2", None]], columns=["product_id", "product_category_name"])
    customers = pd.DataFrame([["c1", "u1", "SP"], ["c2", "u2", "RJ"], ["c3", "u3", "SP"], ["c4", "u1", "SP"]],
                             columns=["customer_id", "customer_unique_id", "customer_state"])
    cats = pd.DataFrame([["perfumaria", "perfumery"]],
                        columns=["product_category_name", "product_category_name_english"])
    return {"orders": orders, "items": items, "payments": payments, "products": products, "customers": customers,
            "categories": cats}


def test_olist_mapping_and_validation():
    conv = olist.convert(olist_frames(), assumed_margin=0.3)
    so = conv.files["sales_orders"][1]
    # o1: two p1 items aggregate to one line; freight 13.29 becomes a FREIGHT line at price 1.00
    o1 = {r["sku"]: r for r in so if r["so_number"] == "o1"}
    assert o1["p1"]["quantity"] == "2" and o1["p1"]["unit_price"] == "58.9000"
    assert o1["FREIGHT"]["quantity"] == "13.29" and o1["FREIGHT"]["unit_price"] == "1.0000"
    assert conv.dropped["order_status_canceled"] == 1 and conv.dropped["payment_zero_value"] == 1
    assert not any(r["so_number"] == "o3" for r in so)
    # customers keyed by the stable unique id: c1 and c4 are the same person
    assert [c["customer_code"] for c in conv.files["customers"][1]] == ["u1", "u2"]
    prods = {p["sku"]: p for p in conv.files["products"][1]}
    assert prods["p1"]["name"].startswith("perfumery") and prods["p1"]["unit_cost"] == "41.23"
    assert prods["p2"]["category"] is None and prods["FREIGHT"]["unit_cost"] == "1.00"
    inv = {i["reference_number"]: i for i in conv.files["invoices"][1]}
    assert inv["o1"]["amount"] == "131.09"  # 2 x 58.90 + 13.29 = payments 100.00 + 31.09
    assert inv["o4"]["invoice_date"] == "2017-12-01"  # not yet approved: purchase date
    # only orders handed to a carrier are shipped
    assert {f["so_number"] for f in conv.files["fulfilments"][1]} == {"o1", "o2"}
    acts = Counter(e["activity"] for e in conv.files["event_log"][1])
    assert acts == {"Order placed": 3, "Payment approved": 2, "Handed to carrier": 2, "Delivered to customer": 1}
    issues = ingest_all(conv, "BRL", olist.INFO.timezone)
    assert not any(code == "unmatched_reference" for (_, code) in issues)


def test_olist_window_and_currency_guard():
    conv = olist.convert(olist_frames(), start="2017-11-01", end="2017-12-01")
    assert {r["so_number"] for r in conv.files["sales_orders"][1]} == {"o2"}
    assert conv.dropped["order_before_start"] == 1 and conv.dropped["order_on_or_after_end"] == 1
    # uploading into an organization with another currency is rejected, not silently converted
    cols, rows = conv.files["sales_orders"]
    pf = parse_file("so.csv", to_csv_parts(rows, cols)[0])
    res = validate_rows(TEMPLATES["sales_orders"], pf.rows, suggest_mapping(TEMPLATES["sales_orders"], pf.columns),
                        org_currency="INR", org_timezone="Asia/Kolkata", known_keys={})
    assert res.rejected == len(rows)


# ---------- Online Retail II ----------

def online_retail_frame():
    rows = [
        ["489434", "85048", "LIGHT", 12, "2009-12-01 07:45", 6.95, 13085.0, "United Kingdom"],
        ["489434", "85048", "LIGHT", 12, "2009-12-01 07:45", 6.00, 13085.0, "United Kingdom"],
        ["489434", "79323P", "PINK LIGHT", 6, "2009-12-01 07:45", 6.75, 13085.0, "United Kingdom"],
        ["489434", "POST", "POSTAGE", 1, "2009-12-01 07:45", 18.0, 13085.0, "United Kingdom"],
        ["C489449", "85048", "LIGHT", -2, "2009-12-01 10:33", 6.95, 13085.0, "United Kingdom"],
        ["489450", "85048", "LIGHT", 3, "2009-12-02 09:00", 6.95, None, "France"],
        ["489451", "79323P", None, 2, "2009-12-02 09:30", 0.0, 12345.0, "Spain"],
        ["489452", "79323p", "PINK LIGHT", 4, "2010-01-05 09:30", 7.00, 12345.0, "Spain"],
    ]
    df = pd.DataFrame(rows, columns=["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price",
                                     "Customer ID", "Country"])
    df["InvoiceDate"] = pd.to_datetime(df["InvoiceDate"])
    return df


def test_online_retail_mapping_and_validation():
    conv = online_retail.convert(online_retail_frame(), assumed_margin=0.4)
    so = {(r["so_number"], r["sku"]): r for r in conv.files["sales_orders"][1]}
    line = so[("489434", "85048")]
    assert line["quantity"] == "24" and line["unit_price"] == "6.4750"  # (12*6.95 + 12*6.00) / 24
    assert so[("489450", "85048")]["customer_code"] == "GUEST"
    assert ("489452", "79323P") in so  # stock codes upper-cased
    assert conv.dropped == {"cancellation_or_return": 1, "non_merchandise_code": 1, "non_positive_price": 1}
    cust = {c["customer_code"]: c for c in conv.files["customers"][1]}
    assert cust["C13085"]["region"] == "United Kingdom" and cust["GUEST"]["segment"] == "guest"
    prods = {p["sku"]: p for p in conv.files["products"][1]}
    assert set(prods) == {"85048", "79323P"} and prods["79323P"]["unit_cost"] == "4.13"  # median 6.875 x 0.6, half up
    assert "fulfilments" not in conv.files and "invoices" not in conv.files
    issues = ingest_all(conv, "GBP", online_retail.INFO.timezone)
    assert not any(code == "unmatched_reference" for (_, code) in issues)


def test_online_retail_window():
    conv = online_retail.convert(online_retail_frame(), start="2010-01-01")
    assert {r["so_number"] for r in conv.files["sales_orders"][1]} == {"489452"}
    assert conv.dropped["before_start"] == 6


# ---------- M5 ----------

def m5_frames():
    cal = pd.DataFrame([[f"2016-01-0{i}", 11549 if i < 3 else 11550, "Mon", f"d_{i}", None, None, None, None,
                         1 if i == 2 else 0] for i in range(1, 5)],
                       columns=["date", "wm_yr_wk", "weekday", "d", "event_name_1", "event_type_1", "event_name_2",
                                "event_type_2", "snap_CA"])
    cal.loc[0, ["event_name_1", "event_type_1"]] = ["NewYear", "National"]
    sales = pd.DataFrame([["FOODS_3_001_CA_1_evaluation", "FOODS_3_001", "FOODS_3", "FOODS", "CA_1", "CA", 2, 0, 3, 1],
                          ["FOODS_3_002_CA_1_evaluation", "FOODS_3_002", "FOODS_3", "FOODS", "CA_1", "CA", 1, 1, 0, 0],
                          ["FOODS_3_001_TX_1_evaluation", "FOODS_3_001", "FOODS_3", "FOODS", "TX_1", "TX", 9, 9, 9, 9]],
                         columns=["id", "item_id", "dept_id", "cat_id", "store_id", "state_id", "d_1", "d_2", "d_3",
                                  "d_4"])
    prices = pd.DataFrame([["CA_1", "FOODS_3_001", 11549, 2.50], ["CA_1", "FOODS_3_001", 11550, 2.00],
                           ["CA_1", "FOODS_3_002", 11550, 1.00], ["TX_1", "FOODS_3_001", 11549, 9.99]],
                          columns=["store_id", "item_id", "wm_yr_wk", "sell_price"])
    return {"sales": sales, "prices": prices, "calendar": cal}


def test_m5_mapping_and_validation():
    conv = m5.convert(m5_frames(), store="CA_1", dept="FOODS_3", start=None, assumed_margin=0.2)
    so = conv.files["sales_orders"][1]
    assert [(r["so_number"], r["sku"], r["quantity"], r["unit_price"]) for r in so] == [
        ("CA_1-2016-01-01", "FOODS_3_001", "2", "2.5000"), ("CA_1-2016-01-03", "FOODS_3_001", "3", "2.0000"),
        ("CA_1-2016-01-04", "FOODS_3_001", "1", "2.0000")]
    # FOODS_3_002 sold on days 1-2 but had no price that week -> dropped and counted; TX store ignored
    assert conv.dropped["sale_without_price"] == 2
    assert {r["sku"] for r in so} == {"FOODS_3_001"}
    assert {r["customer_code"] for r in so} == {"STORE-CA_1"}
    cal = conv.extras["calendar"][1]
    assert cal[0]["event_name_1"] == "NewYear" and [c["date"][-2:] for c in cal] == ["01", "03", "04"]
    issues = ingest_all(conv, "USD", m5.INFO.timezone)
    assert not any(code == "unmatched_reference" for (_, code) in issues)


# ---------- BPI Challenge 2019 ----------

XES = b"""<?xml version="1.0" encoding="UTF-8"?>
<log xes.version="1.0">
 <global scope="trace"><string key="Vendor" value="UNKNOWN"/></global>
 <string key="concept:name" value="BPI Challenge 2019"/>
 %s
</log>"""
TRACE = """<trace><string key="concept:name" value="200000000%d_00001"/><string key="Vendor" value="vendorID_%04d"/>
 <string key="Item Category" value="3-way match, invoice before GR"/><boolean key="Goods Receipt" value="true"/>
 <event><string key="org:resource" value="batch_00"/><string key="concept:name" value="Create Purchase Order Item"/>
  <float key="Cumulative net worth (EUR)" value="298.0"/><date key="time:timestamp" value="2018-01-02T15:44:00.000+01:00"/></event>
 <event><string key="org:resource" value="user_001"/><string key="concept:name" value="Record Goods Receipt"/>
  <date key="time:timestamp" value="2018-01-09T10:00:00.000+01:00"/></event>
</trace>"""


def test_bpi2019_sampling_and_validation():
    xes = XES % "".join(TRACE % (i, i) for i in range(5)).encode()
    conv = bpi2019.convert(io.BytesIO(xes), every=2)
    ev = conv.files["event_log"][1]
    assert {e["case_id"] for e in ev} == {"2000000000_00001", "2000000002_00001", "2000000004_00001"}
    assert ev[0] == {"case_id": "2000000000_00001", "activity": "Create Purchase Order Item",
                     "timestamp": "2018-01-02T15:44:00.000+01:00", "event_id": "2000000000_00001:0000",
                     "process": "P2P", "resource": "batch_00", "object_type": "purchase_order_item",
                     "object_id": "2000000000_00001", "matching_policy": "THREE_WAY_BEFORE_GR"}
    cases = conv.extras["cases"][1]
    assert cases[1]["vendor"] == "vendorID_0002" and cases[1]["goods_receipt"] == "true"
    assert conv.stats["source_cases"] == 5 and conv.stats["source_events"] == 10
    assert conv.dropped["case_not_in_sample"] == 2
    assert bpi2019.convert(io.BytesIO(xes), every=1, max_cases=2).stats["cases"] == 2
    ingest_all(conv, None, bpi2019.INFO.timezone)


# ---------- output ----------

def test_parts_split_and_manifest(tmp_path):
    rows = [{"a": i} for i in range(PART_MAX_ROWS + 5)]
    parts = to_csv_parts(rows, ["a"])
    assert len(parts) == 2 and all(p.startswith(b"a\n") for p in parts)
    assert sum(p.count(b"\n") - 1 for p in parts) == len(rows)

    src = tmp_path / "src.csv"
    src.write_bytes(b"x\n")
    conv = olist.convert(olist_frames())
    m = write_output(conv, olist.INFO, [src], tmp_path / "out")
    assert [f["template"] for f in m["upload_order"]] == ["customers", "products", "sales_orders", "fulfilments",
                                                          "invoices", "payments", "event_log"]
    saved = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert saved["licence"] == "CC BY-NC-SA 4.0" and saved["organization_currency"] == "BRL"
    assert saved["sources"][0]["md5"] == "401b30e3b8b5d629635a5c613cdb7919"  # md5 of "x\n"
    assert saved["assumptions"] and saved["dropped_source_rows"]["order_status_canceled"] == 1
    assert (tmp_path / "out" / "olist_sales_orders.csv").exists()


@pytest.mark.parametrize("mod", [olist, online_retail, m5, bpi2019])
def test_source_info_is_complete(mod):
    i = mod.INFO
    assert i.licence and i.url.startswith("https://") and i.citation and i.timezone and not i.synthetic


# ---------- end to end through the real pipeline ----------

def test_olist_conversion_commits_and_reconciles(client, tmp_path):
    from tests.conftest import org_headers, register_and_login

    u = register_and_login(client)
    r = client.post("/api/v1/organizations", json={"name": "Olist extract", "base_currency": "BRL",
                                                   "timezone": olist.INFO.timezone}, headers=u["headers"])
    assert r.status_code == 201, r.text
    h = org_headers(u, r.json()["id"])
    m = write_output(olist.convert(olist_frames()), olist.INFO, [], tmp_path)
    for f in m["upload_order"]:
        up = client.post("/api/v1/datasets/upload", data={"kind": f["template"], "dataset_name": f"Olist {f['template']}"},
                         files={"file": (f["file"], (tmp_path / f["file"]).read_bytes())}, headers=h)
        assert up.status_code == 201, up.text
        v = up.json()["version"]
        assert v["rejected_rows"] == 0 and v["warning_count"] == 0, (f["file"], v)
        job = client.post(f"/api/v1/datasets/versions/{v['id']}/commit", headers=h)
        assert client.get(f"/api/v1/jobs/{job.json()['id']}", headers=h).json()["status"] == "succeeded"
    job = client.post("/api/v1/reconciliation/runs", headers=h).json()
    res = client.get(f"/api/v1/jobs/{job['id']}", headers=h).json()
    assert res["status"] == "succeeded", res
    run = client.get("/api/v1/reconciliation/runs/latest", headers=h).json()
    assert run["summary"]["trial_balance"]["balanced"] is True
    assert run["is_synthetic"] is False
    errs = client.get(f"/api/v1/reconciliation/runs/{run['id']}/exceptions?check=order_to_cash&severity=error",
                      headers=h).json()
    # Orders with freight (o1) and shipped orders reconcile; the only error is o4, paid up front but never handed to a
    # carrier - a real "billed, not shipped" finding, not a mapping artefact.
    assert [(e["code"], e["object_key"]) for e in errs["items"]] == [("billing_variance", "o4")]
