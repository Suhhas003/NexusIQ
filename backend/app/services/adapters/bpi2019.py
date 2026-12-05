"""BPI Challenge 2019 (4TU.ResearchData, CC BY 4.0) -> NexusIQ P2P event log.

Real purchase-to-pay event log of a large multinational coatings and paints company (2018), one case per purchase
order item. Vendors, users and companies are anonymised in the source.

Mapping
* event_log <- every event: case_id = purchase order item (``<document>_<item>``), activity, timestamp (with the
               source's UTC offset), resource, process P2P, object_type ``purchase_order_item``, and
               matching_policy from the case's item category (``POLICY``), so C1 checks each item against the
               matching policy it was bought under.
* extras/cases.csv <- case attributes (vendor id, company, document type, item category, spend area, goods-receipt
               flag) for reference; not a template.

The log has 251,734 cases and 1,595,923 events, too many for one upload, so the adapter keeps a deterministic sample:
every k-th case in file order (``every``), optionally capped by ``max_cases``. Events are kept as recorded, including
the small number with implausible timestamps (years before 2018) that the challenge documentation mentions.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import BinaryIO

from app.services.adapters.common import Conversion, SourceInfo

INFO = SourceInfo(
    name="bpi2019",
    title="BPI Challenge 2019",
    publisher="4TU.ResearchData (B.F. van Dongen)",
    url="https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1",
    licence="CC BY 4.0",
    citation="van Dongen, B.F. (2019). BPI Challenge 2019. 4TU.ResearchData. "
             "https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1",
    currency=None,
    timezone="Europe/Amsterdam",
)
FILE = "BPI_Challenge_2019.xes"
CASE_ATTRS = {"Vendor": "vendor", "Company": "company", "Document Type": "document_type",
              "Item Category": "item_category", "Spend area text": "spend_area", "Item Type": "item_type",
              "Goods Receipt": "goods_receipt", "GR-Based Inv. Verif.": "gr_based_invoice_verification"}

# BPI 2019 item category -> NexusIQ matching policy (event-log template field ``matching_policy``)
POLICY = {"3-way match, invoice after GR": "THREE_WAY_AFTER_GR",
          "3-way match, invoice before GR": "THREE_WAY_BEFORE_GR",
          "2-way match": "TWO_WAY", "Consignment": "CONSIGNMENT"}


def sources(src: Path) -> list[Path]:
    return [src / FILE]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def convert(stream: BinaryIO, *, every: int = 50, max_cases: int | None = None) -> Conversion:
    conv = Conversion("bpi2019", options={"every": every, "max_cases": max_cases})
    conv.assumptions = [
        f"Deterministic sample: every {every}th case in file order"
        + (f", at most {max_cases} cases" if max_cases else "") + ". Variant frequencies in the sample approximate, "
        "but do not equal, those of the full log.",
        "Only the event log is emitted; the source has no item quantities, so no purchase orders or receipts are "
        "derived from it.",
        "Cumulative net worth (EUR) per event is not mapped (no template field); case attributes are in extras.",
    ]
    events, cases = [], []
    n_cases = n_events_total = 0
    depth = 0
    in_trace = False
    case: dict = {}
    ev: dict | None = None
    trace_events: list[dict] = []
    for action, el in ET.iterparse(stream, events=("start", "end")):
        tag = _local(el.tag)
        if action == "start":
            depth += 1
            if tag == "trace":
                in_trace, case, trace_events = True, {}, []
            elif tag == "event" and in_trace:
                ev = {}
            continue
        depth -= 1
        if tag in ("string", "date", "boolean", "float", "int") and in_trace:
            k, v = el.get("key"), el.get("value")
            if ev is not None:
                ev[k] = v
            elif depth == 2:  # trace-level attribute (log=1, trace=2)
                case[k] = v
        elif tag == "event" and ev is not None:
            trace_events.append(ev)
            ev = None
            el.clear()
        elif tag == "trace":
            in_trace = False
            n_events_total += len(trace_events)
            keep = n_cases % every == 0 and (max_cases is None or len(cases) < max_cases)
            n_cases += 1
            if keep:
                cid = case.get("concept:name")
                cases.append({"case_id": cid, **{v: case.get(k) for k, v in CASE_ATTRS.items()}})
                policy = POLICY.get(case.get("Item Category") or "")
                for i, e in enumerate(trace_events):
                    events.append({"case_id": cid, "activity": e.get("concept:name"),
                                   "timestamp": e.get("time:timestamp"), "event_id": f"{cid}:{i:04d}",
                                   "process": "P2P", "resource": e.get("org:resource") or e.get("User"),
                                   "object_type": "purchase_order_item", "object_id": cid,
                                   "matching_policy": policy})
            el.clear()
    conv.add("event_log", ["case_id", "activity", "timestamp", "event_id", "process", "resource", "object_type",
                           "object_id", "matching_policy"], events)
    conv.extras["cases"] = (["case_id", *CASE_ATTRS.values()], cases)
    conv.drop("case_not_in_sample", n_cases - len(cases))
    conv.stats.update({"source_cases": n_cases, "source_events": n_events_total, "cases": len(cases),
                       "events": len(events),
                       "activities": len({e["activity"] for e in events})})
    return conv
