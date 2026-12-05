"""Shared helpers: summary statistics with confidence intervals, paired comparisons and result files."""

from __future__ import annotations

import json
import math
import platform
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "docs" / "results"
LABEL = "SIMULATED_ON_SYNTHETIC_DATA"


def summary(xs, bounds: tuple[float, float] | None = None) -> dict:
    """Mean, standard deviation and a t-based 95 % confidence interval of the mean (clipped to ``bounds``)."""
    a = np.asarray([x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))], dtype=float)
    n = len(a)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "ci_low": None, "ci_high": None}
    m = float(a.mean())
    sd = float(a.std(ddof=1)) if n > 1 else 0.0
    h = float(stats.t.ppf(0.975, n - 1) * sd / math.sqrt(n)) if n > 1 else 0.0
    lo, hi = m - h, m + h
    if bounds:
        lo, hi = max(lo, bounds[0]), min(hi, bounds[1])
    return {"n": n, "mean": m, "sd": sd, "ci_low": lo, "ci_high": hi}


def paired(a, b) -> dict:
    """Paired difference a - b over the same cases: mean, 95 % CI and a two-sided Wilcoxon signed-rank p-value."""
    x, y = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    d = x - y
    s = summary(d)
    p = None
    if len(d) > 1 and np.any(d != 0):
        try:
            p = float(stats.wilcoxon(x, y, zero_method="zsplit").pvalue)
        except ValueError:
            p = None
    return {**s, "wilcoxon_p": p, "wins": int((d > 0).sum()), "losses": int((d < 0).sum()),
            "ties": int((d == 0).sum())}


def rate(flags) -> dict:
    """A proportion with a Wilson 95 % interval."""
    f = [bool(x) for x in flags if x is not None]
    n = len(f)
    if n == 0:
        return {"n": 0, "k": 0, "rate": None, "ci_low": None, "ci_high": None}
    k = sum(f)
    z = 1.959964
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return {"n": n, "k": k, "rate": p, "ci_low": max(0.0, c - h), "ci_high": min(1.0, c + h)}


@dataclass
class Experiment:
    key: str
    title: str
    question: str
    params: dict
    started: float = field(default_factory=time.perf_counter)
    tables: list[dict] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)
    label: str = LABEL
    status: str = "ran"  # or "skipped: <reason>" when the data it needs is not on this machine

    def table(self, title: str, columns: list[str], rows: list[list], note: str | None = None) -> None:
        self.tables.append({"title": title, "columns": columns, "rows": rows, "note": note})

    def finish(self, out_dir: Path | None = None) -> dict:
        res = {
            "key": self.key, "title": self.title, "question": self.question, "label": self.label,
            "status": self.status,
            "params": self.params, "tables": self.tables, "findings": self.findings,
            "limitations": self.limitations, "raw": self.raw,
            "seconds": round(time.perf_counter() - self.started, 1),
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "environment": {"python": platform.python_version(), "platform": platform.platform(terse=True)},
        }
        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"{self.key}.json").write_text(json.dumps(res, indent=1, default=_json), encoding="utf-8")
        return res


def _json(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def fmt(x, digits: int = 1, pct: bool = False) -> str:
    if x is None:
        return "—"
    if pct:
        return f"{x * 100:.{digits}f} %"
    if abs(x) >= 1000:
        return f"{x:,.0f}"
    return f"{x:.{digits}f}"


def ci(s: dict, digits: int = 1, pct: bool = False) -> str:
    """'mean [low, high]' for a summary() or rate() dict."""
    m = s.get("mean", s.get("rate"))
    if m is None:
        return "—"
    return f"{fmt(m, digits, pct)} [{fmt(s['ci_low'], digits, pct)}, {fmt(s['ci_high'], digits, pct)}]"


def peak_memory_mb() -> float | None:
    """Peak resident memory of this process so far, in MB (Windows: peak working set; Linux/macOS: ru_maxrss)."""
    try:
        import sys
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t)]
            c = PMC()
            c.cb = ctypes.sizeof(PMC)
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi = ctypes.WinDLL("psapi")
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return round(c.PeakWorkingSetSize / 2**20, 1)
            return None
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(r / (2**20 if sys.platform == "darwin" else 1024), 1)
    except Exception:  # noqa: BLE001 - a missing measurement is reported as None, never invented
        return None
