# uk-house-px-anz

UK house price analysis for England and Wales, from public data.

- **v2 (this code, `hpx/`)**: DuckDB + Parquet pipeline that links Land Registry sales to EPC certificates (floor area, rooms, age), re-prices every sale with the local UK HPI, builds its own repeat-sales index, and evaluates a ladder of valuation models on a time split. Design and reasoning: [DESIGN.md](DESIGN.md). Latest numbers: [reports/results.md](reports/results.md).
- **v1 (2024, `init-*.ipynb`)**: the original exploration notebooks, kept as prior art.

## Data

Download into `HPX_DATA` (default `D:/House-Price-Project/data`). Nothing under `data/` or `work/` is committed.

| Path | Source |
|---|---|
| `price-paid-data/pp-complete.csv` | HM Land Registry Price Paid Data, single file: gov.uk "Price Paid Data" downloads page |
| `uk-hpi/UK-HPI-full-file-YYYY-MM.csv` | UK House Price Index data downloads (latest "UK HPI full file") |
| `cpih/CPIH-L522-index-2015-100.csv` | ONS CPIH index, series L522 (MM23), CSV download |
| `epc/certificates/certificates-YYYY.csv` | "Get energy performance of buildings data" (GOV.UK One Login), domestic, download all, unzip the `certificates-*.csv` files |

EPC address fields come with use restrictions (see DESIGN.md). They are used only to join datasets and are never written to `reports/`.

## Run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m hpx all          # or: ingest, match, sales, rsi, model
```

Settings via environment variables: `HPX_DATA`, `HPX_WORK` (Parquet output, default `D:/House-Price-Project/work`), `HPX_MEMORY` (DuckDB memory limit, default 40GB), `HPX_TRAIN_START`, `HPX_CUTOFF`, `HPX_MAX_TRAIN`, `HPX_SAMPLE_PCT` (e.g. `2` to smoke-test the model stage on 2% of properties).

Measured on the first full run: `match` 9 minutes, `sales` 81 minutes, `rsi` under a minute.

The repo lives on an exFAT drive, so git needs a `safe.directory` exception for it.
