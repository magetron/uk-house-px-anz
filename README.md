# uk-house-px-anz

UK house price analysis for England and Wales, from public data.

- **v2 (this code, `hpx/`)**: DuckDB + Parquet pipeline that links Land Registry sales to EPC certificates (floor area, rooms, age), re-prices every sale with the local UK HPI, builds its own repeat-sales index, and evaluates a ladder of valuation models on a time split. Optional stages tune for London and estimate rent and gross yield for every privately rented home. Design and reasoning: [DESIGN.md](DESIGN.md). Latest numbers: [reports/results.md](reports/results.md), [reports/london.md](reports/london.md), [reports/rent.md](reports/rent.md).
- **House Map (`housemap/`)**: a desktop app on top of the pipeline. A map of every home with an EPC: model value, last sale moved to today's prices, the gap between them, rent and yield; filters, sorting, search by place or by flat or house number and postcode (e.g. "28 N4 2WL"), a list of every home at a shared point (a block of flats) sortable by gap, links out to Rightmove, Zoopla and Google Maps, and a Claude Code pane on the right (built like Banker). See [House Map](#house-map) below.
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
| `os-open-uprn/osopenuprn_YYYYMM_csv.zip` | Ordnance Survey "OS Open UPRN", CSV (homes stage: a map point for each home) |

EPC address fields come with use restrictions (see DESIGN.md). They are used only to join datasets and are never written to `reports/`.

## Run

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m hpx all          # ingest, match, sales, rsi, model, report
.\.venv\Scripts\python.exe -m hpx london rent  # optional stages
```

Settings via environment variables: `HPX_DATA`, `HPX_WORK` (Parquet output, default `D:/House-Price-Project/work`), `HPX_MEMORY` (DuckDB memory limit, default 40GB), `HPX_TRAIN_START`, `HPX_CUTOFF`, `HPX_MAX_TRAIN`, `HPX_SAMPLE_PCT` (e.g. `2` to smoke-test the model, london and rent stages on 2% of properties), `HPX_THREADS` (CPU threads for DuckDB and LightGBM, default all; e.g. `12` on a 16-thread PC keeps other programs responsive).

Measured on full runs: `match` 9 minutes, `sales` 81 minutes, `rsi` under a minute, `london` about 15 minutes, `rent` about 11 minutes, `model` with the neural network about 60 minutes, `homes` about 2 hours (20.3M homes; flagging odd last sales takes about 6 minutes of that).

The repo lives on an exFAT drive, so git needs a `safe.directory` exception for it.

## House Map

```powershell
.\.venv\Scripts\python.exe -m hpx homes            # value every home (all of England and Wales), after model and rent
.\.venv\Scripts\python.exe -m housemap shortcut     # makes "House Map.lnk" in this folder; double-click it to open the app
```

Extra data: `os-open-uprn/osopenuprn_YYYYMM_csv.zip` (Ordnance Survey, OS Open UPRN, CSV, from the OS Data Hub
downloads), which places each home at its own point; the `homes` stage converts it to `work/uprn.parquet` on first
run. Map tiles come from OpenStreetMap (set `HOUSEMAP_TILES` to use another server).

The map shows postcode districts or sectors when zoomed out and every home at street level, coloured by the gap
between the model's value and the last sale moved to today with the local index. Last sales that look below market
(perhaps a part share, Right to Buy or family sale) are flagged: those homes are valued without their own sales, drawn hollow, and
left out of gap lists unless "odd sales" is ticked (DESIGN.md, "Odd last sales"). The list on the left shows the
homes in view, sorted as chosen. Click a home for its details and links. If `work/listings.parquet` exists (asking
prices, collected separately), a "For sale" tab lists the homes for sale in view, cheapest against the model for
their area first. The app runs Claude Code on the right in
this folder (`CLAUDE.md` tells it about the data); it can pick homes out onto the map through `work/app/picks.json`.
Everything runs on this PC (`127.0.0.1`); nothing is published.
