"""Fetch the public data the hpx pipeline reads into data/ (see DATA.md).

    .venv/Scripts/python scripts/fetch_data.py                 # list each source: local file, latest remote file
    .venv/Scripts/python scripts/fetch_data.py hpi cpih        # download those (skips a file already present)
    .venv/Scripts/python scripts/fetch_data.py all             # everything except epc
    .venv/Scripts/python scripts/fetch_data.py epc             # needs EPC_TOKEN (DATA.md, "EPC")
    add --force to download again over a file that is already there

Standard library only. Files go to HPX_DATA (default data/ in the repo) under the names hpx/config.py expects;
a download is written to <name>.part and renamed when complete. Large: ppd 5.6 GB, epc about 8 GB zipped (26 GB
unzipped), uprn 0.6 GB. The publishers' URLs were checked on 03/12/2026.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("HPX_DATA", Path(os.environ.get("HPX_ROOT", REPO)) / "data"))
UA = {"User-Agent": "hpx-fetch/1.0 (personal research)"}
ONS = "https://www.ons.gov.uk"
LR_HPI = "https://publicdata.landregistry.gov.uk/market-trend-data/house-price-index-data/UK-HPI-full-file-{}.csv"
EPC_API = "https://api.get-energy-performance-data.communities.gov.uk/api/files/domestic/csv"


def request(url: str, method: str = "GET", headers: dict | None = None):
    return urllib.request.urlopen(urllib.request.Request(url, method=method, headers={**UA, **(headers or {})}),
                                  timeout=60)


def get_json(url: str):
    with request(url) as r:
        return json.load(r)


def head_ok(url: str) -> bool:
    try:
        with request(url, "HEAD"):
            return True
    except Exception:
        return False


def ons_latest(dataset_path: str) -> tuple[str, str]:
    """Latest edition of an ONS dataset: (file URL, release date yyyy-mm-dd). Its URL changes every release."""
    edition = get_json(f"{ONS}{dataset_path}/data")["datasets"][0]["uri"]
    info = get_json(f"{ONS}{edition}/data")
    released = info["description"]["releaseDate"][:10]
    return f"{ONS}/file?uri={edition}/{info['downloads'][0]['file']}", released


# Each source: where it goes, and how to find the latest remote file -> (url, file name).
def src_ppd():
    return "https://price-paid-data.publicdata.landregistry.gov.uk/pp-complete.csv", "pp-complete.csv"


def src_hpi():
    y, m = date.today().year, date.today().month
    for _ in range(6):                     # published monthly, about two months behind
        stamp = f"{y}-{m:02d}"
        if head_ok(LR_HPI.format(stamp)):
            return LR_HPI.format(stamp), f"UK-HPI-full-file-{stamp}.csv"
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    raise RuntimeError("no UK HPI full file found for the last six months")


def src_cpih():
    return (f"{ONS}/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/l522/mm23",
            "CPIH-L522-index-2015-100.csv")


def src_uprn():
    item = next(x for x in get_json("https://api.os.uk/downloads/v1/products/OpenUPRN/downloads")
                if x["area"] == "GB" and x["format"] == "CSV")
    return item["url"], item["fileName"]


def src_pipr():
    url, released = ons_latest("/economy/inflationandpriceindices/datasets/priceindexofprivaterentsukmonthlypricestatistics")
    return url, f"PIPR-monthly-{released}.xlsx"


RENTS = {   # rent stage testing files; fixed URLs (the VOA series ended in Dec 2023, the London one is an ad hoc)
    "PIPR-median-quartiles-by-LA.xlsx":
        f"{ONS}/file?uri=/peoplepopulationandcommunity/housing/datasets/privaterentpricemedianandquartilesenglandandwales/current/privaterentpricemedianandquartilesenglandandwales.xlsx",
    "VOA-private-rental-market-stats-2022-10-to-2023-09.xls":
        f"{ONS}/file?uri=/peoplepopulationandcommunity/housing/datasets/privaterentalmarketsummarystatisticsinengland/october2022toseptember2023/privaterentalmarketstatistics231220.xls",
    "London-rents-by-postcode-district-2025-04-to-2026-03.xlsx":
        f"{ONS}/file?uri=/economy/inflationandpriceindices/adhocs/3389privaterentalmarketinlondonapril2025tomarch2026/londonrentalstatsaccessibleq12026.xlsx",
}

SOURCES = {   # name: (folder under data/, function giving the latest (url, file name), local glob)
    "ppd": ("price-paid-data", src_ppd, "pp-complete.csv"),
    "hpi": ("uk-hpi", src_hpi, "UK-HPI-full-file-*.csv"),
    "cpih": ("cpih", src_cpih, "CPIH-L522-index-2015-100.csv"),
    "uprn": ("os-open-uprn", src_uprn, "osopenuprn_*_csv.zip"),
    "pipr": ("pipr", src_pipr, "PIPR-monthly-*.xlsx"),
}


def download(url: str, dest: Path, headers: dict | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with request(url, headers=headers) as r, open(part, "wb") as f:
        total, done = int(r.headers.get("Content-Length") or 0), 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {dest.name}: {done / 1e9:.2f} of {total / 1e9:.2f} GB", end="", flush=True)
    part.replace(dest)
    print(f"\r  {dest.name}: {dest.stat().st_size / 1e6:,.1f} MB, done" + " " * 20)


def local(folder: str, pattern: str) -> str:
    files = sorted((DATA / folder).glob(pattern))
    if not files:
        return "missing"
    size = files[-1].stat().st_size
    return f"{files[-1].name} ({size / 1e6:,.0f} MB)" if size >= 1e6 else f"{files[-1].name} ({size / 1e3:,.0f} KB)"


def fetch_epc(force: bool) -> None:
    """Bulk domestic EPCs from the GOV.UK service (needs a token), unzipped to epc/certificates/certificates-*.csv."""
    out = DATA / "epc" / "certificates"
    if any(out.glob("certificates-*.csv")) and not force:
        return print(f"epc: already in {out} (use --force to replace)")
    token = os.environ.get("EPC_TOKEN")
    if not token:
        sys.exit("epc: set EPC_TOKEN first: sign in at https://get-energy-performance-data.communities.gov.uk with "
                 "GOV.UK One Login and copy the API token from your account page (DATA.md, 'EPC')")
    zpath = DATA / "epc" / "domestic-csv.zip"
    download(EPC_API, zpath, {"Authorization": f"Bearer {token}"})   # a 302 to a signed S3 link; urllib follows it
    with zipfile.ZipFile(zpath) as z:
        members = [n for n in z.namelist() if re.fullmatch(r"certificates-\d{4}\.csv", Path(n).name)]
        if not members:
            sys.exit(f"epc: no certificates-YYYY.csv in the zip; it holds: {z.namelist()[:20]}")
        out.mkdir(parents=True, exist_ok=True)
        for n in members:
            print(f"  unzipping {Path(n).name}")
            with z.open(n) as src, open(out / Path(n).name, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
    zpath.unlink()                       # the pipeline reads the unzipped files; the zip is 8 GB of duplicate
    print(f"epc: {len(members)} files in {out}")


def main(argv: list[str]) -> None:
    force = "--force" in argv
    names = [a for a in argv if not a.startswith("--")]
    if not names:
        print(f"data folder: {DATA}\n")
        for name, (folder, find, pattern) in SOURCES.items():
            try:
                url, fname = find()
            except Exception as e:
                url, fname = f"({e})", "?"
            print(f"{name:5} have: {local(folder, pattern)}\n      latest: {fname}  {url}")
        print(f"rents have: {', '.join(f for f in RENTS if (DATA / 'rents' / f).exists()) or 'none'}")
        print(f"epc   have: {len(list((DATA / 'epc' / 'certificates').glob('certificates-*.csv')))} certificates-*.csv"
              f" files (download needs EPC_TOKEN)")
        return
    if names == ["all"]:
        names = [*SOURCES, "rents"]
    for name in names:
        if name == "epc":
            fetch_epc(force)
        elif name == "rents":
            for fname, url in RENTS.items():
                dest = DATA / "rents" / fname
                if dest.exists() and not force:
                    print(f"rents: {fname} already there")
                else:
                    download(url, dest)
        elif name in SOURCES:
            folder, find, _ = SOURCES[name]
            url, fname = find()
            dest = DATA / folder / fname
            if dest.exists() and not force:
                print(f"{name}: {fname} already there")
            else:
                print(f"{name}: {url}")
                download(url, dest)
        else:
            sys.exit(f"unknown source {name!r}; choose from {', '.join([*SOURCES, 'rents', 'epc', 'all'])}")


if __name__ == "__main__":
    main(sys.argv[1:])
