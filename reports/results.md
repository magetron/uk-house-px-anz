# Results

Train: matched sales from 2015-01-01 to the cutoff (8,000,000 rows, sampled if over 8,000,000; plus 215,802 validation rows in the last 3 months).
Test: every matched standard sale from 2025-01-01 (1,257,917 sales, 01/01/2025 to 30/10/2026).
Scored on the actual sale price. MdAPE = median absolute percentage error; "within 10%" = share of estimates within 10% of the sale price.

## All test sales

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| prev_sale_index | 931,073 | 10.02% | 49.9% | 75.2% | 0.5% |
| comparables | 1,257,917 | 13.07% | 39.9% | 67.9% | 1.46% |
| hedonic_ridge | 1,257,917 | 11.55% | 44.3% | 73.5% | -0.57% |
| gbm | 1,257,917 | 7.77% | 60.4% | 86.1% | -0.54% |
| mlp | 1,257,917 | 8.11% | 58.6% | 85.1% | -0.75% |
| blend | 1,257,917 | 7.68% | 60.8% | 86.3% | -0.6% |

`prev_sale_index` only covers properties that sold before, so compare it on the subset below.

## Test sales of properties that sold before

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| prev_sale_index | 931,073 | 10.02% | 49.9% | 75.2% | 0.5% |
| comparables | 932,078 | 12.94% | 40.1% | 68.7% | 0.57% |
| hedonic_ridge | 932,078 | 11.39% | 44.8% | 74.5% | -1.61% |
| gbm | 932,078 | 7.27% | 63.3% | 88.4% | -0.43% |
| mlp | 932,078 | 7.58% | 61.6% | 87.6% | -0.67% |
| blend | 932,078 | 7.19% | 63.7% | 88.7% | -0.49% |

## Final model (blend) by property type and area

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| blend, D | 324,621 | 7.75% | 60.5% | 86.4% | 0.31% |
| blend, S | 385,043 | 7.24% | 63.5% | 88.7% | -0.47% |
| blend, T | 350,463 | 7.43% | 62.1% | 87.0% | -0.71% |
| blend, F | 197,790 | 9.11% | 53.8% | 80.4% | -2.36% |
| blend, London | 128,521 | 7.94% | 59.5% | 84.8% | -1.24% |
| blend, rest of England and Wales | 1,129,396 | 7.66% | 60.9% | 86.5% | -0.53% |

## Price ranges (final model)

Each estimate gets an 80% range from the spread of errors in the validation months, by property type x sold
before x London (split conformal; `value_ranges.json`). On the test sales 78.3% of prices fell
inside their range; the median range is 34.9% wide (top over bottom). By type: D 78.1% inside, 34.9% wide; S 78.5% inside, 31.8% wide; T 79.2% inside, 34.6% wide; F 76.6% inside, 40.4% wide.

Feature importance: `gbm_importance.png`. Repeat-sales index vs UK HPI: `rsi_vs_hpi.png`, `rsi_summary.json`.
