# uk-house-px-anz

A UK house price project: the `hpx` pipeline (Land Registry sales + EPC + UK HPI, valuation and rent models; see
README.md and DESIGN.md) and House Map (`housemap/`), a desktop app: a map of every home in England and Wales on the
left, a Claude Code terminal on the right that runs in this folder.

British English, £, dates as dd/mm/yyyy. Keep replies short. Keep the app simple: no fancy or configurable features
unless asked.

## When you're the Claude pane in House Map

- The data is `work/homes.parquet` (one row per home with an EPC). Query it with DuckDB:
  `.venv/Scripts/python -c "import duckdb; print(duckdb.sql('''SELECT ... FROM 'work/homes.parquet' ''').df().to_string())"`.
  Columns: `id` (EPC property id), `lat`, `lon`, `exact` (own OS point, else postcode centre), `postcode`, `district`,
  `la_code` (council), `region`, `ptype` (F flat, T terraced, S semi, D detached), `beds` (studio, 1, 2, 3, 4+; an
  estimate from EPC rooms, or from floor area when the EPC has no room count: `beds_from_area`, most homes built
  since 2012), `area_m2`, `build_year`, `energy` (EPC band), `floor`, `duration` (L/F), `saon`, `paon`,
  `street`, `town`, `locality` (Price Paid address of the last sale; empty if never sold), `last_price`, `last_date`
  (last standard market sale: category A, at least £10,000), `last_price_now` (that sale moved to Sep 2026 with the
  local UK HPI, the council's Sep 2026 level smoothed over its last 3 months against its region: DESIGN.md), `last_new_build`, `n_sales` (sales of any kind), `value` (model value, Sep 2026), `value_lo`/`value_hi` (80% range), `rent_month` (model rent), `gap_pct` (value vs
  last_price_now), `yield_pct` (gross), `odd_sale` (the last standard sale looks below market: perhaps a part share,
  Right to Buy or family sale; such homes are valued without their own sales, and the app leaves them out of gap lists and colours),
  `prev_price_now`/`prev_date` (the sale before the last standard sale, any kind, in Sep 2026 money).
  Councils' names: `work/places.parquet` (kind = 'council').
- To show homes on the map, write `work/app/picks.json`:
  `{"title": "2-beds under £450k in Ealing, value well above last sale", "ids": ["U123", ...], "notes": {"U123": "why"}}`
  (at most 500 ids). The map adds them as a layer and a "Claude's picks" tab within a few seconds.
- What the numbers are: model estimates from public data, not valuations or asking prices. The gap compares the model's
  value with the last sale moved to today by the area's index; a big gap often means work done since the sale, a
  non-standard sale, a new-build premium paid, or a model error. Say so when it matters.
- Asking prices (optional): `work/listings.parquet`, homes for sale in Greater London collected
  outside this repo (`D:/House-Price-Project/rightmove/`) at Patrick's request, shown in the app's "For sale" tab.
  Columns: `id`, `address`, `district`, `lat`, `lon`, `ptype` (F, T, S, D, or H for a house of unstated kind),
  `subtype`, `beds`, `area_m2` (agent's figure), `tenure`, `price` (asking), `price_qualifier`, `model_value`,
  `model_lo`, `model_hi` (the same model as the homes: `model_from` 'home' when the listing sits on exactly one home
  with the same type, bedrooms and size, so that home's value; else 'model', the listing valued with its own size,
  bedrooms and tenure at the nearest similar home, `home_dist` metres away; `home_saon`/`home_paon`/`home_street`/
  `home_postcode` name that home), `gap_pct` (model vs asking), `usual_gap` (median for ordinary listings in the
  district), `rel_gap_pct` (gap minus usual: positive = cheap for its area), flags
  `short_lease`, `shared_ownership`, `retirement`, `cash_only`, `auction`, `development`, `ordinary`, and `url`. The app
  leaves out flagged listings and gaps beyond -50% or +100% unless "odd sales" is ticked; its sort box ranks by
  `rel_gap_pct`, `gap_pct` (%, either way) or model minus asking (£), and can keep only listings with a floor area. Rightmove's terms
  prohibit automated collection: don't fetch listing pages or run the collector unless Patrick asks.
- Investment questions: give the data and what it shows; you're not a licensed financial adviser, so no personal advice.
- You may change the app itself (`housemap/web.py`, `data.py`, `static/app.js`, `app.css`). The map server restarts on
  save and the page reloads; this session keeps running. If the header says the map server isn't responding, fix it and
  run `.venv/Scripts/python -m housemap start`.

## Developing

- Run: `.venv/Scripts/python -m housemap app` (or `House Map.lnk`). Servers: `web` (map, port 54331, auto-reloads)
  and `term` (Claude pane, 54332). Leaflet 1.9.4 and xterm.js are vendored in `housemap/static/vendor/`.
- Data: `python -m hpx homes` rebuilds `homes.parquet` and `places.parquet` (all of England and Wales; set
  `HPX_HOMES_REGION=E12000007` for London only). The app copies them into `work/app/homes.duckdb` on first use after a
  rebuild (about a minute).
- Install packages only into this project's `.venv` (`pip install --no-cache-dir`); nothing global.
- Data layout and how to fetch or rebuild it: DATA.md. `data/` (downloads, 32 GB) and `work/` (built files, 9 GB) are
  directory symlinks to `D:/House-Price-Project/data` and `work`, ignored by git; `scripts/link-data.ps1` remakes
  them. The repo itself lives in Dropbox (`Dropbox/GitHub/uk-house-px-anz`); the data stays on D: and is not synced.
- Never delete through the links: remove a link with `cmd /c rmdir data`, never `Remove-Item -Recurse` on the repo or a
  link (Windows PowerShell 5.1 follows it and deletes the data on D:).
- Never commit data: everything under `data/` and `work/` stays out of git, as do EPC addresses. The GitHub repo is
  public. The Rightmove collector and its data stay out of the repo (DATA.md, "Rightmove").
