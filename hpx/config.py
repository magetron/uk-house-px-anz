"""Paths and threads. Override with environment variables HPX_ROOT, HPX_DATA, HPX_WORK, HPX_THREADS.

By default the data sits in the repo folder: `data/` (downloads) and `work/` (built files). On Patrick's PC both are
directory symlinks to D:/House-Price-Project, ignored by git (DATA.md, `scripts/link-data.ps1`)."""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("HPX_ROOT", REPO))
DATA = Path(os.environ.get("HPX_DATA", ROOT / "data"))
WORK = Path(os.environ.get("HPX_WORK", ROOT / "work"))
REPORTS = REPO / "reports"
# CPU threads for DuckDB and LightGBM. Set lower (e.g. 12 of 16) to keep other programs on the PC responsive.
THREADS = int(os.environ.get("HPX_THREADS", os.cpu_count() or 4))

PPD_CSV = DATA / "price-paid-data" / "pp-complete.csv"
EPC_GLOB = DATA / "epc" / "certificates" / "certificates-*.csv"
CPIH_CSV = DATA / "cpih" / "CPIH-L522-index-2015-100.csv"


def hpi_csv() -> Path:
    """Latest UK HPI full file in the data folder."""
    files = sorted((DATA / "uk-hpi").glob("UK-HPI-full-file-*.csv"))
    if not files:
        raise FileNotFoundError(f"No UK-HPI-full-file-*.csv in {DATA / 'uk-hpi'}")
    return files[-1]


def work(name: str) -> Path:
    WORK.mkdir(parents=True, exist_ok=True)
    return WORK / f"{name}.parquet"


def report(name: str) -> Path:
    REPORTS.mkdir(parents=True, exist_ok=True)
    return REPORTS / name


def posix(p: Path) -> str:
    return p.as_posix()
