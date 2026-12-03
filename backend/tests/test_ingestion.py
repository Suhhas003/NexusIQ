"""Phase 2: Business Data Hub — upload, mapping, validation, versioning, commit, lineage, isolation."""

import io

from openpyxl import Workbook

from tests.conftest import create_org, org_headers, register_and_login

SUPPLIERS_CSV = (
    "supplier_code,name,lead_time_days,payment_terms_days,capacity_per_week,currency\n"
    "S1,Alpha Foods,7,30,\"1,200\",INR\n"
    "S2,Beta Oils,10,45,800,\n"
    "S3,Gamma Traders,,,,INR\n"
)

PRODUCTS_CSV = "sku,name,unit_cost,unit_price\nP1,Rice,500,700\nP2,Oil,130,165\n"


def _setup(client, name="Data Org"):
    u = register_and_login(client)
    org = create_org(client, u, name)
    return u, org, org_headers(u, org)


def _upload(client, h, kind, content, filename=None, **form):
    data = {"kind": kind, **{k: str(v) for k, v in form.items()}}
    files = {"file": (filename or f"{kind}.csv", content if isinstance(content, bytes) else content.encode())}
    return client.post("/api/v1/datasets/upload", data=data, files=files, headers=h)


def _commit(client, h, version_id):
    r = client.post(f"/api/v1/datasets/versions/{version_id}/commit", headers=h)
    assert r.status_code == 202, r.text
    job = client.get(f"/api/v1/jobs/{r.json()['id']}", headers=h).json()  # background task ran
    return job


def test_templates_listed_and_downloadable(client):
    _, _, h = _setup(client)
    t = client.get("/api/v1/datasets/templates", headers=h).json()
    kinds = {x["kind"] for x in t}
    assert {"suppliers", "purchase_orders", "goods_receipts", "sales_orders", "fulfilments", "invoices", "payments",
            "event_log", "inventory_snapshot", "cash_balance", "customers", "products"} == kinds
    r = client.get("/api/v1/datasets/templates/purchase_orders.csv", headers=h)
    assert r.status_code == 200 and r.text.startswith("po_number,supplier_code,sku")


def test_upload_validate_commit_suppliers(client):
    _, _, h = _setup(client)
    r = _upload(client, h, "suppliers", SUPPLIERS_CSV)
    assert r.status_code == 201, r.text
    d = r.json()
    v = d["version"]
    assert v["status"] == "validated" and v["version_no"] == 1
    assert (v["row_count"], v["accepted_rows"], v["rejected_rows"]) == (3, 3, 0)
    assert d["mapping_problems"] == []
    # thousands separator normalised; missing currency defaulted to org currency
    assert d["preview"][0]["normalized"]["capacity_per_week"] == "1200.0000"
    assert d["preview"][1]["normalized"]["currency"] == "INR"
    # source values preserved exactly
    assert d["preview"][0]["data"]["capacity_per_week"] == "1,200"
    prof = d["profile"]["fields"]["lead_time_days"]
    assert prof["missing"] == 1 and prof["present"] == 2
    assert [s["step"] for s in d["lineage"]] == ["parsed", "mapping_suggested", "validated"]

    job = _commit(client, h, v["id"])
    assert job["status"] == "succeeded", job
    assert job["result"]["entities"]["suppliers"] == {"created": 3, "updated": 0}
    ents = client.get("/api/v1/entities/suppliers", headers=h).json()
    assert ents["total"] == 3
    s3 = next(e for e in ents["items"] if e["code"] == "S3")
    assert s3["lead_time_days"] is None  # missing evidence kept as missing, not invented
    assert s3["source_version_id"] == v["id"] and s3["source_row"] == 3 and s3["is_synthetic"] is False
    ver = client.get(f"/api/v1/datasets/versions/{v['id']}", headers=h).json()
    assert ver["version"]["status"] == "committed"
    assert ver["lineage"][-1]["step"] == "committed"


def test_manual_mapping_when_headers_unrecognised(client):
    _, _, h = _setup(client)
    csv_text = "Vendor Ref,Vendor Title,LT\nS1,Alpha,7\n"
    d = _upload(client, h, "suppliers", csv_text).json()
    assert d["version"]["status"] == "uploaded"
    assert any("Required field(s) not mapped" in p for p in d["mapping_problems"])
    vid = d["version"]["id"]
    r = client.put(f"/api/v1/datasets/versions/{vid}/mapping",
                   json={"mapping": {"supplier_code": "Vendor Ref", "name": "No Such Column"}}, headers=h)
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_mapping"
    r = client.put(f"/api/v1/datasets/versions/{vid}/mapping",
                   json={"mapping": {"supplier_code": "Vendor Ref", "name": "Vendor Title", "lead_time_days": "LT"}},
                   headers=h)
    assert r.status_code == 200
    assert r.json()["version"]["status"] == "validated" and r.json()["version"]["accepted_rows"] == 1


def test_row_level_validation_errors(client):
    _, _, h = _setup(client)
    csv_text = (
        "po_number,supplier_code,sku,ordered_qty,unit_cost,order_date,promised_date,currency\n"
        "PO1,S1,P1,10,500,2026-09-01,2026-09-08,INR\n"      # ok (unmatched refs -> warnings)
        "PO1,S1,P1,5,500,2026-09-01,,INR\n"                  # duplicate key (PO1,P1)
        "PO2,S1,P1,abc,500,2026-09-01,,INR\n"                # invalid number
        "PO3,S1,P1,10,500,01/09/2026,,INR\n"                 # non-ISO date
        "PO4,,P1,10,500,2026-09-01,,INR\n"                   # missing required
        "PO5,S1,P1,10,500,2026-09-01,,USD\n"                 # currency mismatch
        "PO6,S1,P1,-4,500,2026-09-01,,INR\n"                 # below minimum
        "PO7,S1,P1,10,500,2026-09-05,2026-09-01,INR\n"       # promised before order -> warning only
        "PO1,S9,P2,3,130,2026-09-02,,INR\n"                  # header conflict for PO1
    )
    d = _upload(client, h, "purchase_orders", csv_text).json()
    v = d["version"]
    assert (v["accepted_rows"], v["rejected_rows"]) == (2, 7)
    rows = client.get(f"/api/v1/datasets/versions/{v['id']}/rows?status=rejected&limit=50", headers=h).json()
    codes = {r["row_number"]: {e["code"] for e in r["errors"] if e["severity"] == "error"} for r in rows["items"]}
    assert codes == {2: {"duplicate_key"}, 3: {"invalid_number"}, 4: {"invalid_date"}, 5: {"missing_required"},
                     6: {"currency_mismatch"}, 7: {"out_of_range"}, 9: {"header_conflict"}}
    warn = client.get(f"/api/v1/datasets/versions/{v['id']}/issues?severity=warning", headers=h).json()
    wcodes = {(i["row_number"], i["code"]) for i in warn["items"]}
    assert (8, "promised_before_order") in wcodes
    assert (1, "unmatched_reference") in wcodes  # supplier S1 / product P1 not committed yet
    # rejected rows are preserved with their source values
    assert rows["items"][1]["data"]["ordered_qty"] == "abc"


def test_references_resolve_after_master_data_committed(client):
    _, _, h = _setup(client)
    _commit(client, h, _upload(client, h, "suppliers", SUPPLIERS_CSV).json()["version"]["id"])
    _commit(client, h, _upload(client, h, "products", PRODUCTS_CSV).json()["version"]["id"])
    po = ("po_number,supplier_code,sku,ordered_qty,unit_cost,order_date\n"
          "PO1,S1,P1,10,500,2026-09-01\nPO1,S1,P2,4,130,2026-09-01\nPO2,S99,P1,1,500,2026-09-02\n")
    d = _upload(client, h, "purchase_orders", po).json()
    issues = client.get(f"/api/v1/datasets/versions/{d['version']['id']}/issues", headers=h).json()["items"]
    assert [(i["row_number"], i["code"], i["field"]) for i in issues if i["code"] == "unmatched_reference"] == [
        (3, "unmatched_reference", "supplier_code")]
    job = _commit(client, h, d["version"]["id"])
    assert job["result"]["entities"] == {"purchase_orders": {"created": 2, "updated": 0},
                                         "purchase_order_lines": {"created": 3, "updated": 0}}
    # The PO with an unknown supplier is retained (visible exception), not dropped.
    pos = client.get("/api/v1/entities/purchase_orders", headers=h).json()["items"]
    assert {p["po_number"]: p["supplier_code"] for p in pos} == {"PO1": "S1", "PO2": "S99"}


def test_timezone_and_datetime_normalisation(client):
    _, _, h = _setup(client)  # default org timezone Asia/Kolkata (+05:30)
    csv_text = ("receipt_number,po_number,sku,received_qty,received_at\n"
                "G1,PO1,P1,5,2026-09-03T11:00:00\nG2,PO1,P2,5,2026-09-03T11:00:00Z\nG3,PO1,P3,5,yesterday\n")
    d = _upload(client, h, "goods_receipts", csv_text).json()
    rows = d["preview"]
    assert rows[0]["normalized"]["received_at"] == "2026-09-03T05:30:00+00:00"
    assert rows[1]["normalized"]["received_at"] == "2026-09-03T11:00:00+00:00"
    assert rows[2]["status"] == "rejected"


def test_versioning_idempotency_and_upsert(client):
    _, _, h = _setup(client)
    first = _upload(client, h, "suppliers", SUPPLIERS_CSV, dataset_name="Suppliers master").json()
    _commit(client, h, first["version"]["id"])
    dup = _upload(client, h, "suppliers", SUPPLIERS_CSV, dataset_name="Suppliers master")
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "duplicate_upload"
    assert dup.json()["error"]["details"]["version_id"] == first["version"]["id"]

    changed = SUPPLIERS_CSV.replace("S3,Gamma Traders,,,,INR", "S3,Gamma Traders,14,30,500,INR")
    second = _upload(client, h, "suppliers", changed, dataset_id=first["dataset"]["id"]).json()
    assert second["version"]["version_no"] == 2
    job = _commit(client, h, second["version"]["id"])
    assert job["result"]["entities"]["suppliers"] == {"created": 0, "updated": 3}
    s3 = next(e for e in client.get("/api/v1/entities/suppliers", headers=h).json()["items"] if e["code"] == "S3")
    assert s3["lead_time_days"] == 14 and s3["source_version_id"] == second["version"]["id"]
    ds = client.get(f"/api/v1/datasets/{first['dataset']['id']}", headers=h).json()
    assert [v["version_no"] for v in ds["versions"]] == [1, 2] and ds["version_count"] == 2
    # committed versions cannot be re-mapped or re-committed
    assert client.put(f"/api/v1/datasets/versions/{first['version']['id']}/mapping",
                      json={"mapping": {"supplier_code": "supplier_code", "name": "name"}},
                      headers=h).status_code == 409
    assert client.post(f"/api/v1/datasets/versions/{first['version']['id']}/commit", headers=h).status_code == 409
    # kind mismatch on an existing dataset
    r = _upload(client, h, "products", PRODUCTS_CSV, dataset_id=first["dataset"]["id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "kind_mismatch"


def test_xlsx_upload(client):
    _, _, h = _setup(client)
    wb = Workbook()
    ws = wb.active
    ws.append(["sku", "name", "unit_cost", "unit_price", "category"])
    ws.append(["X1", "Tea", 190, 275.5, "Beverages"])
    ws.append(["X2", "Sugar", 210, 250, None])
    buf = io.BytesIO()
    wb.save(buf)
    d = _upload(client, h, "products", buf.getvalue(), filename="products.xlsx").json()
    assert d["version"]["accepted_rows"] == 2
    assert d["preview"][0]["normalized"]["unit_price"] == "275.5000"
    assert d["lineage"][0]["details"]["file_type"] == "xlsx"


def test_parse_errors(client):
    _, _, h = _setup(client)
    for content, name, fragment in [
        (b"", "x.csv", "empty"),
        (b"sku,name\nA,B\n", "x.txt", "Unsupported"),
        (b"sku,SKU,name\nA,B,C\n", "x.csv", "Duplicate column"),
        (b"not a zip", "x.xlsx", "not an Excel workbook"),
        (b"sku,name\nA,B,C,D\n", "x.csv", "more values"),
    ]:
        r = _upload(client, h, "products", content, filename=name)
        assert r.status_code == 422, (name, r.text)
        assert r.json()["error"]["code"] == "parse_error" and fragment in r.json()["error"]["message"]
    r = _upload(client, h, "nonsense", PRODUCTS_CSV)
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_template"


def test_commit_with_no_accepted_rows_fails_job(client):
    _, _, h = _setup(client)
    d = _upload(client, h, "products", "sku,name,unit_cost,unit_price\nP1,Rice,-1,700\n").json()
    assert d["version"]["accepted_rows"] == 0
    job = _commit(client, h, d["version"]["id"])
    assert job["status"] == "failed" and job["error"].startswith("nothing_to_commit")
    v = client.get(f"/api/v1/datasets/versions/{d['version']['id']}", headers=h).json()["version"]
    assert v["status"] == "validated"  # not left half-committed


def test_payment_direction_checked_against_invoice_type(client):
    _, _, h = _setup(client)
    inv = ("invoice_number,invoice_type,counterparty_code,reference_number,invoice_date,due_date,amount\n"
           "AP1,AP,S1,PO1,2026-09-01,2026-10-01,1000\nAR1,AR,C1,SO1,2026-09-01,2026-09-16,500\n"
           "AR2,ar,C1,SO2,2026-09-05,2026-09-01,10\n")
    d = _upload(client, h, "invoices", inv).json()
    assert d["version"]["rejected_rows"] == 1  # AR2 due before invoice date
    _commit(client, h, d["version"]["id"])
    pay = ("payment_number,invoice_number,payment_date,amount,direction\n"
           "PY1,AP1,2026-10-01,1000,OUT\nPY2,AR1,2026-09-16,500,OUT\n")
    d = _upload(client, h, "payments", pay).json()
    rej = client.get(f"/api/v1/datasets/versions/{d['version']['id']}/rows?status=rejected", headers=h).json()
    assert [(r["row_number"], r["errors"][0]["code"]) for r in rej["items"]] == [(2, "direction_mismatch")]


def test_event_log_ids_derived_deterministically(client):
    _, _, h = _setup(client)
    log = ("case_id,activity,timestamp,process\nPO1,Create Purchase Order,2026-09-01T10:00:00,P2P\n"
           "PO1,Record Goods Receipt,2026-09-08T11:00:00,p2p\nSO1,Create Sales Order,2026-09-01T09:00:00,\n")
    d = _upload(client, h, "event_log", log).json()
    n = [r["normalized"] for r in d["preview"]]
    assert all(x["event_id"].startswith("ev-") for x in n)
    assert [x["process"] for x in n] == ["P2P", "P2P", "OTHER"]
    d2 = _upload(client, h, "event_log", log + "\n", dataset_name="Event log copy").json()  # different bytes
    assert [r["normalized"]["event_id"] for r in d2["preview"]] == [x["event_id"] for x in n]


def test_dataset_tenant_isolation(client):
    _, _, h1 = _setup(client, "Org One")
    d = _upload(client, h1, "products", PRODUCTS_CSV).json()
    _, _, h2 = _setup(client, "Org Two")
    vid, dsid = d["version"]["id"], d["dataset"]["id"]
    for url in (f"/api/v1/datasets/versions/{vid}", f"/api/v1/datasets/versions/{vid}/rows",
                f"/api/v1/datasets/versions/{vid}/issues", f"/api/v1/datasets/{dsid}"):
        assert client.get(url, headers=h2).status_code == 404, url
    assert client.post(f"/api/v1/datasets/versions/{vid}/commit", headers=h2).status_code == 404
    assert client.get("/api/v1/datasets", headers=h2).json()["total"] == 0
    # same dataset name is allowed in another org
    assert _upload(client, h2, "products", PRODUCTS_CSV).status_code == 201


def test_unauthenticated_upload_rejected(client):
    r = client.post("/api/v1/datasets/upload", data={"kind": "products"},
                    files={"file": ("p.csv", PRODUCTS_CSV.encode())})
    assert r.status_code == 401
