"""Command line: convert a public dataset into upload-ready NexusIQ template CSVs.

    python -m app.services.adapters olist
    python -m app.services.adapters online_retail_ii --start 2011-09-01 --end 2011-12-01
    python -m app.services.adapters m5 --store CA_1 --dept FOODS_3
    python -m app.services.adapters bpi2019 --every 50

Reads from ``data/external/<dataset>/`` and writes to ``data/converted/<dataset>/`` (both git-ignored) by default.
Upload the CSVs in the order listed in ``manifest.json`` to an organization with the stated currency and timezone.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from app.services.adapters import bpi2019, m5, olist, online_retail
from app.services.adapters.common import write_output

ROOT = Path(__file__).resolve().parents[4]
SRC_DIRS = {"olist": "olist", "online_retail_ii": "online_retail_ii", "m5": "m5", "bpi2019": "bpi_2019"}


def main(argv: list[str] | None = None) -> int:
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
