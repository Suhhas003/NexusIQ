"""Command line: convert a public dataset into upload-ready NexusIQ template CSVs.

    python -m app.services.adapters olist
    python -m app.services.adapters online_retail_ii --start 2011-09-01 --end 2011-12-01
    python -m app.services.adapters m5 --store CA_1 --dept FOODS_3
    python -m app.services.adapters bpi2019 --every 50
    python -m app.services.adapters complete online_retail_ii --start 2011-03-01 --end 2011-12-01 --top 40

    python -m app.services.adapters load ../data/converted/m5_completed --owner-email you@example.com \
        --org-name "M5 Walmart CA_1 (real sales)"

``complete`` reads an already converted retail dataset and adds the reconstructed suppliers, purchasing, stock,
invoices, payments and cash it lacks (see ``complete.py``); output goes to ``data/converted/<dataset>_completed/``.

Reads from ``data/external/<dataset>/`` and writes to ``data/converted/<dataset>/`` (both git-ignored) by default.
Upload the CSVs in the order listed in ``manifest.json`` to an organization with the stated currency and timezone.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from datetime import date

from app.services.adapters import bpi2019, complete, m5, olist, online_retail
from app.services.adapters.common import write_output

ROOT = Path(__file__).resolve().parents[4]
SRC_DIRS = {"olist": "olist", "online_retail_ii": "online_retail_ii", "m5": "m5", "bpi2019": "bpi_2019"}


def _complete(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="python -m app.services.adapters complete")
    p.add_argument("dataset", choices=["online_retail_ii", "m5"])
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--top", type=int, default=40)
    p.add_argument("--src", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    src = a.src or ROOT / "data" / "converted" / a.dataset
    out = a.out or ROOT / "data" / "converted" / f"{a.dataset}_completed"
    t0 = time.perf_counter()
    m = complete.complete(src, out, start=date.fromisoformat(a.start), end=date.fromisoformat(a.end), top=a.top)
    print(json.dumps({"out": str(out), "seconds": round(time.perf_counter() - t0, 1), "rows": m["row_counts"],
                      "reconstruction": m["reconstruction"]}, indent=2))
    return 0


def _load(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="python -m app.services.adapters load")
    p.add_argument("folder", type=Path)
    p.add_argument("--owner-email", required=True, help="an existing user; becomes the organization's owner")
    p.add_argument("--org-name", required=True, help="created if this user has no organization of that name")
    a = p.parse_args(argv)
    from app.db.session import SessionLocal
    from app.services.adapters.load import load_into_new_org
    t0 = time.perf_counter()
    with SessionLocal() as db:
        r = load_into_new_org(db, owner_email=a.owner_email, org_name=a.org_name, folder=a.folder)
    print(json.dumps({**r, "seconds": round(time.perf_counter() - t0, 1)}, indent=2, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "complete":
        return _complete(argv[1:])
    if argv and argv[0] == "load":
        return _load(argv[1:])
    p = argparse.ArgumentParser(prog="python -m app.services.adapters", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dataset", choices=sorted(SRC_DIRS))
    p.add_argument("--src", type=Path, help="source folder (default data/external/<dataset>)")
    p.add_argument("--out", type=Path, help="output folder (default data/converted/<dataset>)")
    p.add_argument("--start", help="first day to keep, YYYY-MM-DD")
    p.add_argument("--end", help="first day to exclude, YYYY-MM-DD")
    p.add_argument("--assumed-margin", type=float, help="gross margin used to set unit cost (source has no cost)")
    p.add_argument("--no-events", action="store_true", help="olist: skip the O2C event log")
    p.add_argument("--store", default="CA_1", help="m5: store id")
    p.add_argument("--dept", default="FOODS_3", help="m5: department id, or ALL")
    p.add_argument("--max-items", type=int, help="m5: keep the first N items")
    p.add_argument("--every", type=int, default=50, help="bpi2019: keep every k-th case")
    p.add_argument("--max-cases", type=int, help="bpi2019: cap on sampled cases")
    a = p.parse_args(argv)

    src = a.src or ROOT / "data" / "external" / SRC_DIRS[a.dataset]
    out = a.out or ROOT / "data" / "converted" / a.dataset
    margin = {} if a.assumed_margin is None else {"assumed_margin": a.assumed_margin}
    t0 = time.perf_counter()
    if a.dataset == "olist":
        info, srcs = olist.INFO, olist.sources(src)
        conv = olist.convert(olist.load(src), start=a.start, end=a.end, events=not a.no_events, **margin)
    elif a.dataset == "online_retail_ii":
        info, srcs = online_retail.INFO, online_retail.sources(src)
        conv = online_retail.convert(online_retail.load(src), start=a.start, end=a.end, **margin)
    elif a.dataset == "m5":
        dept = None if a.dept.upper() == "ALL" else a.dept
        info, srcs = m5.INFO, m5.sources(src)
        opts = {"start": a.start} if a.start else {}
        conv = m5.convert(m5.load(src, a.store, dept), store=a.store, dept=dept, end=a.end, max_items=a.max_items,
                          **opts, **margin)
    else:
        info, srcs = bpi2019.INFO, bpi2019.sources(src)
        with (src / bpi2019.FILE).open("rb") as f:
            conv = bpi2019.convert(f, every=a.every, max_cases=a.max_cases)
    manifest = write_output(conv, info, srcs, out)
    print(json.dumps({"out": str(out), "seconds": round(time.perf_counter() - t0, 1), "stats": manifest["stats"],
                      "dropped": manifest["dropped_source_rows"],
                      "files": [(f["file"], f["rows"]) for f in manifest["upload_order"]]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
