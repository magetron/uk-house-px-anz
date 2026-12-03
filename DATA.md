# Data: where it lives, how to get it, how to rebuild it

Nothing in this file is committed data: `data/` and `work/` are ignored by git, and the GitHub repo is public.
Sizes and URLs as checked on 03/12/2026. Sizes are as Windows shows them (1 GB = 1024 MB).

## Layout

```
Dropbox/GitHub/uk-house-px-anz/      the repo (synced by Dropbox, pushed to GitHub)
  data  -> D:\House-Price-Project\data   symlink: downloads, 32 GB, never synced or committed
  work  -> D:\House-Price-Project\work   symlink: built files, 9 GB, never synced or committed
D:\House-Price-Project\rightmove\        Rightmove collector (private, outside the repo on purpose)
```

`hpx/config.py` reads `data/` and `work/` in the repo folder (override with `HPX_DATA`, `HPX_WORK` or `HPX_ROOT`).
Once the two links resolve, the project is self-contained. Dropbox syncs a symlink as a link, not the files behind
it, so the 41 GB stays on D:.

- Make or repair the links (needs Windows Developer Mode, or an admin prompt):
  `powershell -ExecutionPolicy Bypass -File scripts\link-data.ps1` (default `D:\House-Price-Project`; `-Root <folder>`
  for another drive).
- On a PC without the data: run the link script with any empty folder as `-Root`, then fetch and rebuild (below).
- Remove a link with `cmd /c rmdir data`. Never `Remove-Item -Recurse` the repo or a link: Windows PowerShell 5.1
  follows directory symlinks and would delete the data on D:.
- `.gitignore` lists them as `/data` and `/work` with no trailing slash. `data/` would not match a symlink, and git would
  offer to commit the link.

## Downloads (`data/`, 32 GB)

`scripts/fetch_data.py` does all of this except EPC, which needs a sign-in token:

```powershell
.venv\Scripts\python.exe scripts\fetch_data.py              # list: what you have, and the latest file online
.venv\Scripts\python.exe scripts\fetch_data.py hpi pipr     # download those (skips files already present)
.venv\Scripts\python.exe scripts\fetch_data.py all          # everything except epc
$env:EPC_TOKEN = "..."; .venv\Scripts\python.exe scripts\fetch_data.py epc
```

A newer monthly file sits next to the old one; the pipeline uses the latest by name.

| Name | File under `data/` | Size | Source (direct URL) | Updated |
|---|---|---|---|---|
| ppd | `price-paid-data/pp-complete.csv` | 5.2 GB | HM Land Registry Price Paid Data, single file: `https://price-paid-data.publicdata.landregistry.gov.uk/pp-complete.csv` (page: gov.uk "Price Paid Data: single file") | file dated 27/11/2026 |
| epc | `epc/certificates/certificates-YYYY.csv` (2008 to 2026, 19 files) | 26 GB unzipped, about 8 GB zipped | MHCLG "Get energy performance of buildings data", domestic, all: `https://api.get-energy-performance-data.communities.gov.uk/api/files/domestic/csv` (needs a token) | 1st of each month |
| hpi | `uk-hpi/UK-HPI-full-file-YYYY-MM.csv` | 34 MB | UK HPI full file: `https://publicdata.landregistry.gov.uk/market-trend-data/house-price-index-data/UK-HPI-full-file-YYYY-MM.csv` (latest 2026-09) | monthly, about 2 months behind |
| cpih | `cpih/CPIH-L522-index-2015-100.csv` | 4 KB | ONS CPIH index L522 (MM23): `https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/l522/mm23` (ONS names it "CPIH INDEX 00…csv"; the script renames it) | monthly |
| uprn | `os-open-uprn/osopenuprn_YYYYMM_csv.zip` | 592 MB | Ordnance Survey OS Open UPRN, GB, CSV: `https://api.os.uk/downloads/v1/products/OpenUPRN/downloads?area=GB&format=CSV&redirect` (no key; the list at `.../OpenUPRN/downloads` names the current file and its md5) | about every 6 weeks |
| pipr | `pipr/PIPR-monthly-YYYY-MM-DD.xlsx` (release date) | 19 MB | ONS "Price Index of Private Rents, UK: monthly price statistics". The file URL changes every release; the script reads ONS's JSON (`<dataset page>/data`, then the newest edition's `/data`) | monthly |
| rents | `rents/PIPR-median-quartiles-by-LA.xlsx` | 2 MB together | ONS "Private rent price median and quartiles, England and Wales" (`.../current/...` URL, stable) | last 18/11/2026, next not announced |
| rents | `rents/VOA-private-rental-market-stats-2022-10-to-2023-09.xls` | | ONS "Private rental market summary statistics in England", Oct 2022 to Sep 2023 (series ended Dec 2023) | no longer |
| rents | `rents/London-rents-by-postcode-district-2025-04-to-2026-03.xlsx` | | ONS ad hoc 3389 "Private rental market in London: April 2025 to March 2026" | one-off |
| (rightmove) | `rightmove/listings.jsonl` etc. | 69 MB | not public: see "Rightmove" | |

Exact URLs for the rent files are in `scripts/fetch_data.py` (`RENTS`). All sources are Open Government Licence v3
(OS Open UPRN: OGL), with two limits on addresses:

- EPC address and postcode fields may be used only for energy-efficiency purposes or under a copyright exception
  (such as non-commercial research), and anyone given the data must get the same notice. The pipeline uses them only
  to join certificates to sales and never writes them to `reports/` or git.
- Price Paid address fields: personal or non-commercial use, or residential price information services.

### EPC (the one manual step)

1. Sign in at `https://get-energy-performance-data.communities.gov.uk` with GOV.UK One Login.
2. Copy the API bearer token from your account page.
3. `$env:EPC_TOKEN = "<token>"; .venv\Scripts\python.exe scripts\fetch_data.py epc`. The script downloads
   `domestic-csv.zip` (the API answers with a redirect to a signed link), unzips the `certificates-YYYY.csv` files into
   `epc/certificates/` and deletes the zip. Not yet tested end to end: the endpoint and token route come from the
   service's API docs. If the zip's layout differs, the script stops and prints what the zip holds.
   Browser route instead: download "domestic, all" after signing in and unzip the `certificates-*.csv` files yourself.

## Built files (`work/`, 9 GB)

All rebuilt from `data/` by the pipeline; nothing here needs backing up except where noted.

| File | Size | Made by |
|---|---|---|
| `ppd`, `epc`, `hpi`, `cpih.parquet` | 1.6 GB, 1.5 GB, 2 MB, 4 KB | `hpx ingest` |
| `match.parquet` | 502 MB | `hpx match` (9 min) |
| `sales.parquet` | 2.5 GB | `hpx sales` (81 min) |
| `rsi.parquet` | 1 MB | `hpx rsi` (under a minute) |
| `predictions.parquet`, `gbm_model.txt`, `mlp_model.pkl` | 83 MB, 107 MB, 2 MB | `hpx model` (about 60 min) |
| `rents.parquet` | 75 MB | `hpx rent` (about 11 min) |
| `uprn.parquet`, `homes.parquet`, `places.parquet` | 486 MB, 944 MB, 1 MB | `hpx homes` (about 2 hours) |
| `app/homes.duckdb` | 1.4 GB | House Map, on first open after `hpx homes` (about a minute) |
| `app/` other files | small | House Map's state: log, window profile, Claude pane session, picks, `share.json` (sharing settings; keep) |
| `listings.parquet` | 16 MB | `D:/House-Price-Project/rightmove/compare.py`, from the Rightmove data and `homes.parquet` |
| `listings_snapshot_2026-12-01.parquet` | 16 MB | dated copy of `listings.parquet`; never overwrite (also archived, below) |
| `listings_comps.parquet` | 16 MB | dated 30/11/2026; no code in the repo or the collector reads it |
| `duckdb-tmp/` | empty | DuckDB spill space |

Rebuild everything (about 5 hours plus `ingest`, from the full runs measured in README.md):

```powershell
.venv\Scripts\python.exe -m hpx all          # ingest, match, sales, rsi, model, report
.venv\Scripts\python.exe -m hpx london rent
.venv\Scripts\python.exe -m hpx homes
.venv\Scripts\python.exe -I D:\House-Price-Project\rightmove\compare.py   # only if the Rightmove data is there
```

New downloads give newer sales and indices, so a rebuild moves the model's numbers and reports slightly.

## Rightmove (private, not re-downloadable)

Asking prices for Greater London homes for sale, collected on 30/11/2026 by `D:/House-Price-Project/rightmove/harvest.py`
into `data/rightmove/` (`listings.jsonl`, 81,245 lines, 76,233 listings). Rightmove's terms prohibit automated
collection; Patrick accepted that risk for personal use. Never commit or publish the collector or its data, and
don't run the collector unless Patrick asks.

An archived copy (data, the 01/12/2026 valued snapshot, and the collector scripts as they were) is in Patrick's
Dropbox at `/Archive/rightmove-greater-london-2026-11-30/`, with its own README. That folder isn't synced to this
PC; get it from the Dropbox website if D: is lost. New collection runs go in a new dated archive folder.

## Why the data isn't in Dropbox or GitHub

- GitHub: the repo is public; GitHub refuses files over 100 MB (`pp-complete.csv` is 5.2 GB); EPC addresses and
  Rightmove data must not be published; and everything public can be fetched again with the script.
- Dropbox: 41 GB, and a full rebuild rewrites most of the 9 GB in `work/`, which Dropbox would upload again; DuckDB writing
  while Dropbox syncs also risks locked files. Only the part that can't be fetched again (Rightmove) is archived there.
