# uk-house-px-anz v2: design

Goal: estimate what a residential property in England and Wales would sell for, from public data, and measure how good the estimate is on sales the model has never seen.

## What changed from the 2024 notebooks

The 2024 notebooks (`v1/init-*.ipynb`, kept as prior art) loaded Price Paid Data into pandas, attached latitude/longitude by postcode, and divided each price by a country-level UK HPI index. Three limits:

- Price Paid Data has no size information (no floor area, no rooms), so two flats in one postcode look identical.
- The inflation adjustment used England or Wales as a whole, so a 2005 sale in Kensington and one in Hull were adjusted by the same index.
- Columns 11 to 14 were mislabelled (Locality, Town/City, District, County are shifted by one), so `district == "LONDON"` filtered on Town/City.

## Data (all under `HPX_DATA`, default `data/` in the repo, never committed; fetching: DATA.md)

| Source | File | Gives us | Licence |
|---|---|---|---|
| HM Land Registry Price Paid Data | `price-paid-data/pp-complete.csv` | every registered sale since Jan 1995: price, date, address, D/S/T/F/O type, new build, tenure | OGL v3 |
| EPC register (MHCLG), domestic certificates | `epc/certificates/certificates-YYYY.csv` | floor area, habitable rooms, built form, construction age band, energy rating, UPRN, local authority code | OGL v3, except address fields (see below) |
| UK House Price Index | `uk-hpi/UK-HPI-full-file-YYYY-MM.csv` | monthly index by local authority, region and country, split by property type | OGL v3 |
| ONS CPIH (series L522) | `cpih/CPIH-L522-index-2015-100.csv` | general inflation, monthly | OGL v3 |
| ONS Price Index of Private Rents (PIPR), monthly | `pipr/PIPR-monthly-YYYY-MM-DD.xlsx` | geometric mean rent and index by council, by property type or by bedrooms (not both), from Jan 2015 | OGL v3 |
| ONS private rent median and quartiles | `rents/PIPR-median-quartiles-by-LA.xlsx` | monthly median and quartile rents by council and bedrooms (incl. studios), last 12 months | OGL v3 |
| ONS/VOA private rental market statistics | `rents/VOA-private-rental-market-stats-2022-10-to-2023-09.xls` | count, mean, quartiles of rents by council and bedrooms, Oct 2022 to Sep 2023 (England) | OGL v3 |
| ONS private rental market in London (ad hoc) | `rents/London-rents-by-postcode-district-2025-04-to-2026-03.xlsx` | count, mean, quartiles of rents by London postcode district and bedrooms | OGL v3 |

EPC address fields (`address1-3`, `postcode`) may only be used for purposes related to the energy performance of buildings unless covered by a copyright exception or an OS / Royal Mail licence. This project uses them only to join certificates to sales inside the pipeline, and never commits or publishes them. Check the licence page before publishing anything derived from addresses.

## Architecture

DuckDB over Parquet, one stage per command, every stage re-runnable:

```
ingest   CSV -> Parquet with typed, correctly named columns     work/{ppd,epc,hpi,cpih}.parquet
match    Price Paid property  <->  EPC property                    work/match.parquet
sales    each sale + nearest certificate + local index + CPIH      work/sales.parquet
rsi      our own repeat-sales index, compared with UK HPI         work/rsi.parquet, reports/rsi_*.png
model    train and evaluate the model ladder on a time split       reports/results.md, work/{predictions.parquet,gbm_model.txt}
report   phone-friendly charts and worked examples                 reports/*.png, reports/examples.md
london   (optional) national vs London-tuned models                reports/london.md
rent     (optional) rent and gross yield for every rented home     work/rents.parquet, reports/rent.md
homes    (optional) value, last sale and rent for every home, mapped work/{homes,places,uprn}.parquet (for House Map)
```

Run with `python -m hpx <stage>` or `python -m hpx all` (all = ingest to report).

## Approach 1: give every sale a size (entity resolution)

Price Paid and EPC describe the same buildings with differently formatted addresses ("FLAT 3, 12 FOO ROAD" vs "Flat 3", "12 Foo Road"). Fuzzy matching 32M sales against 30M certificates naively is too slow, so matching is blocked and scored:

1. Collapse both sides to properties: Price Paid by (postcode, SAON, PAON, street); EPC by UPRN where present.
2. Pass 1, exact block: same postcode and same sorted set of number tokens (`12`, `3`, `98A`; ordinals like `1ST` don't count). Score candidates by token containment (share of Price Paid tokens found in the EPC address), break ties by Jaccard similarity. Accept the best candidate only if it is strictly better than the runner-up.
3. Pass 2, loose block: for what's left, same postcode and the Price Paid numbers are a subset of the EPC numbers (e.g. EPC also carries the building number). Stricter score threshold.
4. Each sale takes the latest certificate lodged on or before the sale date (ASOF join), or failing that the earliest one after it.

## Approach 2: put every price in the same money

- **Local market index**: each sale is re-priced to the latest UK HPI month using the index for its own local authority and property type (fallback: region, then country). `price_adj = price * HPI[area, type, ref] / HPI[area, type, sale month]`. Models learn on `price_adj`, so a 2012 sale and a 2024 sale are directly comparable.
- **Smoothed reference level**: a council's newest index months rest on few registered sales and swing. In the Sep 2026 file, Kensington and Chelsea flats fell 13.8% from June to September while London flats fell 2.5%, and the file gives no sales count yet for August and September. Every value in a council is scaled by its reference level, so `HPI[area, type, ref]` for a council is its region's latest level times the council-to-region ratio averaged (geometric mean) over the last 3 months (`hpx.sales.index_tables`). Regions and countries keep their published latest level. Effect on the Sep 2026 flat levels: Kensington and Chelsea +3.6%, City of London +6.7%, Westminster +3.1%, Brent −2.7%; half of the council series that change move by 0.7% or less.
- **General inflation**: `price_real` deflates by CPIH instead, for "real terms" questions.
- **Our own index**: a Case-Shiller style repeat-sales index (BMN regression on 3-stage weighted pairs of sales of the same property) built from Price Paid alone, by region. It is a check on UK HPI and a way to build indices for areas or segments UK HPI doesn't publish.

## Approach 3: a ladder of models, each must beat the last

All models predict `log(price_adj)`; predictions are converted back to sale-month pounds with the same index.

| Model | Idea |
|---|---|
| `prev_sale_index` | Last sale price of the same property, moved by the local index. Only works for repeat sales. |
| `comparables` | Median £/m² of recent sales in the same postcode sector and property type, times floor area. What an estate agent does. |
| `hedonic_ridge` | Log-linear regression on size, rooms, type, age, energy rating and postcode sector fixed effects. Interpretable. |
| `gbm` | LightGBM on structure + location encodings (out-of-fold target encoding by postcode area, district, sector, sector x type, postcode unit and block of flats) + previous sale when there is one (its price moved by the index, how long ago, whether it was a new build, how many sales before). |
| `mlp` | A 3-layer neural network (256-128-64, scikit-learn) on the same features, predicting the gap from the sector x type £/m² times floor area. |
| `blend` | The final model: a weighted average of `gbm` and `mlp` in logs, the weight chosen on the validation months. |

## Evaluation

- Time split, no shuffling: train on sales from 2015 up to the cutoff (default: test = sales on or after 01/01/2025), test on everything after. The last 3 months before the cutoff are held out for early stopping.
- Metrics used by the automated valuation (AVM) industry: median absolute percentage error (MdAPE), share of estimates within 10% and 20% of the sale price (PPE10, PPE20).
- Known optimism:
  - the test conversion uses the UK HPI for the sale month, which in real life is published about two months later;
  - when a property has no certificate before the sale, the sale takes the first certificate after it, which may describe the property after a buyer's extension.

## First results (data to October 2026)

- **Matching**: 78.2% of 16.6M Price Paid properties linked to an EPC property (12.96M in pass 1, 38k in pass 2). Sales with a certificate: about 67% in 1995, 85% in 2009, 95-98% from 2012 (`reports/sales_coverage.json`).
- **Local index**: 99.99% of standard sales are re-priced with their own local authority's UK HPI series.
- **Repeat-sales index**: 11.4M pairs. Annual growth correlates with UK HPI at 0.99 for England and Wales (0.965 to 0.994 by region); mean gap in annual growth 0.7 percentage points nationally. Note the 2026 UK HPI files are based Jan 2023 = 100, so the comparison rebases both to Jan 2015.
- **Models** (test: 1.26M sales from 01/01/2025, full table in `reports/results.md`):

| Model | MdAPE | Within 10% | Within 20% |
|---|---:|---:|---:|
| `prev_sale_index` (repeat sales only) | 10.0% | 49.9% | 75.2% |
| `comparables` | 13.1% | 39.9% | 67.9% |
| `hedonic_ridge` | 11.6% | 44.3% | 73.5% |
| `gbm`, first version (Nov 2026) | 8.0% | 59.0% | 85.0% |
| `gbm` | 7.8% | 60.4% | 86.1% |
| `mlp` | 8.1% | 58.6% | 85.1% |
| `blend` (final: 0.2 `mlp` + 0.8 `gbm`) | 7.7% | 60.8% | 86.3% |
| `blend` on repeat sales | 7.2% | 63.7% | 88.7% |

What moved LightGBM from the first version (each step tested on a 25% sample of properties, same split, before the full run):

| Step | Within 10%, sample |
|---|---:|
| First version | 58.0% |
| A home's own earlier sales left out of its location encodings at prediction time | 58.0% |
| + previous sale was a new build, number of earlier sales | 58.3% |
| + postcode-unit and block-of-flats encodings | 58.7% |
| + 30/70 blend with the neural network (same rows) | 59.4% |

Leaving a home's own sales out changes nothing at area, district and sector level, but it is what makes the postcode and
block encodings safe: in training they never contain the home's own sales (out-of-fold by property), so at prediction
time they mustn't either. The neural network alone is weaker than LightGBM (57.5% on the sample), as is usual for
tables like this, but its errors differ enough for the blend to beat both. LightGBM stopped at 5,767 of its 6,000 rounds
on the full data, still improving slowly. Two runs with the same settings differ by about 0.1 point (multithreaded
LightGBM is not bit-for-bit repeatable).

Flats are still the hardest (MdAPE 9.1%, 53.8% within 10%, median bias -2.4%); London 7.9% and 59.5%. By sale price,
the model pulls towards the middle: sales under £100k are over-valued by 16% at the median and sales over £1m
under-valued by 6% (`by_price_band.png`). Within 10% ranges from 54% (North East) to 66% (East of England).

Price ranges (below): 78.3% of test prices fell inside their 80% range (flats 76.6%); the median range is 35% wide.

## Approach 4: tune for London

Same split, 128,521 London test sales (49.5% of them flats). `python -m hpx london`. LightGBM only (no neural network);
first version (Nov 2026) and now, after the national model gained new-build history and postcode and block encodings:

| Variant | MdAPE, first | Within 10%, first | MdAPE, now | Within 10%, now |
|---|---:|---:|---:|---:|
| National model | 8.22% | 58.1% | 8.05% | 58.9% |
| National model + extra trees fitted on London only (fine-tune) | 8.15% | 58.5% | 8.04% | 59.0% |
| London-only model, area to sector x type encodings | 8.08% | 58.9% | 8.00% | 59.2% |
| London-only + postcode-unit and block-of-flats encodings | 8.02% | 59.1% | 7.93% | 59.6% |

Tuning for London buys under a point, and the national blend (7.94%, 59.5% on the same sales) now matches the best
London-only model, so the app uses the national one. In London the block-of-flats encoding still doesn't help flats
(54.3% within 10% with it, 54.8% without), even with a flat's own sales now left out of its block's encoding at
prediction time; nationally it does (51.0% to 51.5% on the sample). Why London differs is open: possibly fewer sales per
block in new developments, or service charges and lease lengths that differ within a block.

## Approach 5: rent for every rented home

There is no open record of individual rents, so rents are anchored to ONS statistics (built from VOA rent officer data) and spread across homes by the sale-price model. `python -m hpx rent`:

1. Rented stock: 3.15M homes whose latest EPC, lodged in the last 10 years, says "rented (private)".
2. Each is valued at September 2026 with the national LightGBM (same features as for sales; never-sold homes take their type from the EPC).
3. Within each council x property type, the ONS geometric mean rent is shared out: `log rent = log ONS[council, type] + slope * log value + bedroom effect - (cell mean of the same)`. Each cell's geometric mean then equals the ONS figure. A slope of 1 means rent rises in step with value (every home in the cell has the same gross yield); below 1, dearer homes have lower yields.
4. Councils are split in two by code. The slope and bedroom effects are fitted on half A against three sources at once, each weighted equally (mean absolute log error): ONS bedroom geometric means, ONS bedroom lower quartile / median / upper quartile, and ONS London postcode-district quartiles for districts in half A councils. Half B, and the VOA 2022-23 statistics, are only used to test.

Held-out median error (share of groups within 10% in brackets); a group is one area's homes with a given number of bedrooms. London districts are those in half B councils (299 groups):

| Method | ONS averages | ONS medians | ONS lower and upper quartiles | VOA medians, 2022-23 | London postcode districts |
|---|---:|---:|---:|---:|---:|
| Council average for every home | 21.4% (28%) | 27.7% (27%) | 23.0% (24%) | 22.9% (24%) | 20.3% (29%) |
| Council x property type | 13.3% (44%) | 11.8% (40%) | 13.6% (40%) | 11.2% (42%) | 13.1% (36%) |
| First version: slope 1.0, fitted to averages only | 3.0% (97%) | 3.8% (89%) | 9.4% (55%) | 5.5% (78%) | 6.5% (67%) |
| Slope 0.475, fitted to averages and quartiles (final) | 2.2% (99%) | 2.8% (96%) | 3.0% (94%) | 4.4% (85%) | 4.9% (76%) |

The final model: rent rises with value to the power 0.475 within a council and type, so a home worth twice as much rents for about 1.39 times as much. Bedroom effects at the same value: 1 bed 0.93x, 3 bed 1.11x, 4+ bed 1.32x the 2 bed rent. Two richer variants were tried and not kept, because neither lowered the half A error by 0.05 points: separate slopes for the area's price level (postcode district) and the home's difference from it (0.45 and 0.475), and extra slopes above the typical value.

Lessons from getting there:

- ONS "rental price" is a geometric mean (PIPR notes), so the anchor is geometric.
- EPCs give habitable rooms, not bedrooms. `rooms - 1` put 27% of rented homes in 4+ beds against 7.5% of ONS rents, and every 4+ group came out about 26% low. `rooms - 2` for houses with 4+ rooms (living + dining) gives a mix close to the ONS one (2 bed: 45.5% vs 43.1%).
- With the median error as the objective, the 4+ group (a quarter of the groups) could be far off without changing the score; the mean error counts every group. `rent.md` reports error by bedroom group.
- Averages alone cannot pin down the slope: the first version, fitted only to bedroom averages, ended at 1.0 (the top of its grid), giving every home in a cell the same yield. Its spread of rents within a group was more than twice the ONS spread (median log upper/lower quartile ratio 0.28 vs 0.13), and in London it overstated rents in dearer districts (about 4% for each 10% of district value, within the same council). Adding the quartiles and the London districts to the fit brought the slope down to 0.475 and improved every held-out test.

Median gross yield (12 x rent / value) runs from 5.9% (East of England) to 8.8% (North East); London 6.3% (`rent_yield_by_region.png`). Within London it falls from 7.8% for homes under £300k to 4.6% at £750k-1m and 2.6% above £2m (`rent_yield_london_by_value.png`). (Figures with the final blended sale-price model; the slope fit came out the same, 0.475.) These yields come from our values and ONS-anchored rents, not from observed lets. The model has no noise term, so it compares its spread of rents directly with the ONS quartiles.

## Approach 6: a value for every home, on a map (House Map)

`python -m hpx homes` values every home that has an EPC (20.5M properties, latest certificate each) as if it sold in the
reference month, with the final model, and works out its rent with the rent model. Each home is placed at its own point
from OS Open UPRN (the EPC carries the UPRN for 98%), else at the centre of its postcode's homes. Alongside the value:

- the last standard market sale (Price Paid category A, at least £10,000), and that price moved to the reference month
  with the local UK HPI;
- the gap between the two: positive when the model's value is above the indexed last sale. Last sales that look below
  market are flagged (next section); the app leaves them, and gaps below -50% or above +100%, out of gap lists, gap
  filters and gap colours unless "odd sales" is ticked;
- an 80% range for the value (below);
- bedrooms: from the EPC's habitable rooms (as in the rent stage). 2.8M homes (13.8%; 82% of those built 2012-19
  and 95% of those built since 2020) have no room count, so they get the commonest bedroom count among homes of the
  same type and floor area (5 m² bands) built since 2000 that have one (`beds_from_area`), and their rent follows.
  On a held-out fifth of homes built since 2012 that do have a room count, this matched 71% of the time and was
  within one bedroom 97% of the time. Without it, the app's bedroom filter left out nearly every new build.

House Map (`housemap/`) shows them: postcode districts or sectors when zoomed out, every home at street level, a list of
the homes in view or in a chosen place (council, postcode district, town, postcode) sorted by gap, yield or price, and
links out to Rightmove, Zoopla and Google Maps for each home (there are no asking prices to compare: Rightmove's terms
prohibit scraping). It is built like Banker: its own window, a local server, Claude Code in a pane on the right that can
query the data and pin homes onto the map.

## Odd last sales

Some category A sales are not a full price for the whole home: shared-ownership part shares, discounted sales such as
Right to Buy, sales between relatives. They show up as a model value far above the indexed sale, and they topped House
Map's gap lists. The gap alone can't tell such a sale from a model error, so we checked it against evidence the
valuation doesn't use: the same home's sale before (any kind, at least £10,000 in today's money). Among homes valued
within 20% of their last sale, 3.3% had a sale before worth 1.4 times the last or more; the share rises with the gap
(homes with a standard sale, Sep 2026 data):

| Value vs last sale | Homes | With a sale before | Sale before ≥ 1.4 × last |
|---|---:|---:|---:|
| -20% to +20% | 10,508,385 | 6,321,712 | 3.3% |
| +20% to +35% | 441,266 | 161,617 | 21.9% |
| +35% to +50% | 143,755 | 48,434 | 36.6% |
| +50% to +67% | 74,213 | 23,725 | 46.2% |
| +67% to +100% | 62,257 | 18,608 | 55.0% |
| +100% or more | 60,337 | 16,264 | 66.8% |

The rule (`hpx/homes.py`, `flag_odd_sales`): the value is at least 50% above the last sale, or at least 20% above it
and the sale before was at least 1.4 times the last. A high sale before on its own is not enough: for 2,500 sampled
homes with a gap under 20% and such a sale before, valuing them without their own sales left the median gap at +0.7%,
so their last sale fits the model's view of the home. The rule flags 249,829 homes, 2.0% of homes with a standard
sale (5.1% of those last sold before 2000, 1.6% of those sold since 2015). Four in five are houses. Of flagged homes
with a sale before, 48% (last sold before 2000) to 83% (sold since 2015) had that sale at 1.4 times the last or more.

A flagged home is valued again without its own sales, since the previous-sale features pull the value towards the
odd price. For 2,500 sampled homes at least 50% above their last sale this raised the value by 7% at the median, and
90% stayed at least 50% above the sale. Valued that way, though, ordinary sold homes come out about 6% lower (probably
because homes that had not sold since 1995 sell cheaper, which the model has learnt), so each run measures that shift on a 1-in-200
sample of ordinary sold homes, by property type and London or not, and scales the flagged homes' values back up by it
(x1.05 to x1.08). In all, flagged homes' values rose 14% at the median: 10% for terraced houses outside London, 21%
for flats outside London.

Not caught: shares of about 75% and other sales within the model's usual error, and short leases (Price Paid records
only leasehold or freehold, not the lease length).

## Price ranges

Split conformal prediction: in the 3 validation months (used only to stop LightGBM's training and to set the blend
weight), take the spread of log(actual / estimate) by property type x sold before x London, and put the 10th to 90th
percentiles around every new estimate. The test sales check how often the price really lands inside
(`results.md`, `value_ranges.json`).

## Next ideas

- Raise the LightGBM round cap and tune; it had not converged.
- Latitude/longitude from the ONS Postcode Directory and spatial smoothing (neighbouring sectors) instead of sector categories.
- Leave odd sales (see "Odd last sales") out of training as well, both as prices to learn and as previous sales; House Map only flags the last sale of each home.
- For House Map's values, refit on every sale up to the latest month: the saved model stops at the test cutoff (01/01/2025).
- Use EPC improvement history (new certificate after extension) to model renovation uplift.
