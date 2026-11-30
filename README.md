# uk-house-px-anz

UK house price analysis for England and Wales, from public data.

- **v2 (this code, `hpx/`)**: DuckDB + Parquet pipeline that links Land Registry sales to EPC certificates (floor area, rooms, age), re-prices every sale with the local UK HPI, builds its own repeat-sales index, and evaluates a ladder of valuation models on a time split. Optional stages tune for London and estimate rent and gross yield for every privately rented home. Design and reasoning: [DESIGN.md](DESIGN.md). Latest numbers: [reports/results.md](reports/results.md), [reports/london.md](reports/london.md), [reports/rent.md](reports/rent.md).
- **v1 (2024, `init-*.ipynb`)**: the original exploration notebooks, kept as prior art.

## Data

Download into `HPX_DATA` (default `D:/House-Price-Project/data`). Nothing under `data/` or `work/` is committed.

| Path | Source |
|---|---|
| `price-paid-data/pp-complete.csv` | HM Land Registry Price Paid Data, single file: gov.uk "Price Paid Data" downloads page |
| `uk-hpi/UK-HPI-full-file-YYYY-MM.csv` | UK House Price Index data downloads (latest "UK HPI full file") |
| `cpih/CPIH-L522-index-2015-100.csv` | ONS CPIH index, series L522 (MM23), CSV download |
| `epc/certificates/certificates-YYYY.csv` | "Get energy performance of buildings data" (GOV.UK One Login), domestic, download all, unzip the `certificates-*.csv` files |
| `pipr/PIPR-monthly-YYYY-MM-DD.xlsx` | ONS "Price Index of Private Rents, UK: monthly price statistics" (rent stage) |
| `rents/PIPR-median-quartiles-by-LA.xlsx` | ONS "Private rent price median and quartiles, England and Wales" (rent stage, testing) |
| `rents/VOA-private-rental-market-stats-2022-10-to-2023-09.xls` | ONS "Private rental market summary statistics in England", Oct 2022 to Sep 2023 (rent stage, testing) |
| `rents/London-rents-by-postcode-district-2025-04-to-2026-03.xlsx` | ONS ad hoc "Private rental market in London: April 2025 to March 2026" (rent stage, testing) |

EPC address fields come with use restrictions (see DESIGN.md). They are used only to join datasets and are never written to `reports/`.

## Run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m hpx all          # ingest, match, sales, rsi, model, report
.\.venv\Scripts\python.exe -m hpx london rent  # optional stages
```

Settings via environment variables: `HPX_DATA`, `HPX_WORK` (Parquet output, default `D:/House-Price-Project/work`), `HPX_MEMORY` (DuckDB memory limit, default 40GB), `HPX_TRAIN_START`, `HPX_CUTOFF`, `HPX_MAX_TRAIN`, `HPX_SAMPLE_PCT` (e.g. `2` to smoke-test the model, london and rent stages on 2% of properties), `HPX_THREADS` (CPU threads for DuckDB and LightGBM, default all; e.g. `12` on a 16-thread PC keeps other programs responsive).

Measured on full runs: `match` 9 minutes, `sales` 81 minutes, `rsi` under a minute, `model` about 20 minutes, `london` about 7 minutes, `rent` about 11 minutes.

The repo lives on an exFAT drive, so git needs a `safe.directory` exception for it.
