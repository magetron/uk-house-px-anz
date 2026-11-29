# uk-house-px-anz v2: design

Goal: estimate what a residential property in England and Wales would sell for, from public data, and measure how good the estimate is on sales the model has never seen.

## What changed from the 2024 notebooks

The 2024 notebooks (`init-*.ipynb`, kept as prior art) loaded Price Paid Data into pandas, attached latitude/longitude by postcode, and divided each price by a country-level UK HPI index. Three limits:

- Price Paid Data has no size information (no floor area, no rooms), so two flats in one postcode look identical.
- The inflation adjustment used England or Wales as a whole, so a 2005 sale in Kensington and one in Hull were adjusted by the same index.
- Columns 11 to 14 were mislabelled (Locality, Town/City, District, County are shifted by one), so `district == "LONDON"` filtered on Town/City.

## Data (all under `HPX_DATA`, default `D:/House-Price-Project/data`, never committed)

| Source | File | Gives us | Licence |
|---|---|---|---|
| HM Land Registry Price Paid Data | `price-paid-data/pp-complete.csv` | every registered sale since Jan 1995: price, date, address, D/S/T/F/O type, new build, tenure | OGL v3 |
| EPC register (MHCLG), domestic certificates | `epc/certificates/certificates-YYYY.csv` | floor area, habitable rooms, built form, construction age band, energy rating, UPRN, local authority code | OGL v3, except address fields (see below) |
| UK House Price Index | `uk-hpi/UK-HPI-full-file-YYYY-MM.csv` | monthly index by local authority, region and country, split by property type | OGL v3 |
| ONS CPIH (series L522) | `cpih/CPIH-L522-index-2015-100.csv` | general inflation, monthly | OGL v3 |

EPC address fields (`address1-3`, `postcode`) may only be used for purposes related to the energy performance of buildings unless covered by a copyright exception or an OS / Royal Mail licence. This project uses them only to join certificates to sales inside the pipeline, and never commits or publishes them. Check the licence page before publishing anything derived from addresses.

## Architecture

DuckDB over Parquet, one stage per command, every stage re-runnable:

```
ingest   CSV -> Parquet with typed, correctly named columns     work/{ppd,epc,hpi,cpih}.parquet
match    Price Paid property  <->  EPC property                    work/match.parquet
sales    each sale + nearest certificate + local index + CPIH      work/sales.parquet
rsi      our own repeat-sales index, compared with UK HPI         work/rsi.parquet, reports/rsi_*.png
model    train and evaluate the model ladder on a time split       reports/results.md
```

Run with `python -m hpx <stage>` or `python -m hpx all`.

## Approach 1: give every sale a size (entity resolution)

Price Paid and EPC describe the same buildings with differently formatted addresses ("FLAT 3, 12 FOO ROAD" vs "Flat 3", "12 Foo Road"). Fuzzy matching 32M sales against 30M certificates naively is too slow, so matching is blocked and scored:

1. Collapse both sides to properties: Price Paid by (postcode, SAON, PAON, street); EPC by UPRN where present.
2. Pass 1, exact block: same postcode and same sorted set of number tokens (`12`, `3`, `98A`; ordinals like `1ST` don't count). Score candidates by token containment (share of Price Paid tokens found in the EPC address), break ties by Jaccard similarity. Accept the best candidate only if it is strictly better than the runner-up.
3. Pass 2, loose block: for what's left, same postcode and the Price Paid numbers are a subset of the EPC numbers (e.g. EPC also carries the building number). Stricter score threshold.
4. Each sale takes the latest certificate lodged on or before the sale date (ASOF join), or failing that the earliest one after it.

## Approach 2: put every price in the same money

- **Local market index**: each sale is re-priced to the latest UK HPI month using the index for its own local authority and property type (fallback: region, then country). `price_adj = price * HPI[area, type, ref] / HPI[area, type, sale month]`. Models learn on `price_adj`, so a 2012 sale and a 2024 sale are directly comparable.
- **General inflation**: `price_real` deflates by CPIH instead, for "real terms" questions.
- **Our own index**: a Case-Shiller style repeat-sales index (BMN regression on 3-stage weighted pairs of sales of the same property) built from Price Paid alone, by region. It is a check on UK HPI and a way to build indices for areas or segments UK HPI doesn't publish.

## Approach 3: a ladder of models, each must beat the last

All models predict `log(price_adj)`; predictions are converted back to sale-month pounds with the same index.

| Model | Idea |
|---|---|
| `prev_sale_index` | Last sale price of the same property, moved by the local index. Only works for repeat sales. |
| `comparables` | Median £/m² of recent sales in the same postcode sector and property type, times floor area. What an estate agent does. |
| `hedonic_ridge` | Log-linear regression on size, rooms, type, age, energy rating and postcode sector fixed effects. Interpretable. |
| `gbm` | LightGBM on structure + location encodings (out-of-fold target encoding by postcode area/district/sector) + previous sale when there is one. |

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
| `hedonic_ridge` | 11.5% | 44.4% | 73.6% |
| `gbm` | 8.0% | 58.9% | 84.9% |
| `gbm` on repeat sales | 7.5% | 61.7% | 87.2% |

Flats are the hardest (MdAPE 9.5%, median bias -2.3%). LightGBM was still improving at its 3,000-round cap.

## Next ideas

- Raise the LightGBM round cap and tune; it had not converged.
- Latitude/longitude from the ONS Postcode Directory and spatial smoothing (neighbouring sectors) instead of sector categories.
- Prediction intervals (quantile GBM or conformal prediction).
- Detect non-market sales (right-to-buy, family transfers) and flag them instead of letting them add noise.
- Use EPC improvement history (new certificate after extension) to model renovation uplift.
