# Results

Train: matched sales from 2015-01-01 to the cutoff (8,000,000 rows, sampled if over 8,000,000; plus 215,802 validation rows in the last 3 months).
Test: every matched standard sale from 2025-01-01 (1,257,917 sales, 01/01/2025 to 30/10/2026).
Scored on the actual sale price. MdAPE = median absolute percentage error; "within 10%" = share of estimates within 10% of the sale price.

## All test sales

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| prev_sale_index | 931,072 | 10.02% | 49.9% | 75.2% | 0.5% |
| comparables | 1,257,917 | 13.07% | 39.9% | 67.9% | 1.45% |
| hedonic_ridge | 1,257,917 | 11.53% | 44.3% | 73.5% | -0.56% |
| gbm | 1,257,917 | 7.77% | 60.4% | 86.0% | -0.52% |
| mlp | 1,257,917 | 8.09% | 58.7% | 84.9% | -0.35% |
| blend | 1,257,917 | 7.66% | 60.9% | 86.3% | -0.48% |

`prev_sale_index` only covers properties that sold before, so compare it on the subset below.

## Test sales of properties that sold before

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| prev_sale_index | 931,072 | 10.02% | 49.9% | 75.2% | 0.5% |
| comparables | 932,078 | 12.94% | 40.1% | 68.7% | 0.57% |
| hedonic_ridge | 932,078 | 11.37% | 44.8% | 74.6% | -1.64% |
| gbm | 932,078 | 7.29% | 63.3% | 88.4% | -0.42% |
| mlp | 932,078 | 7.53% | 61.8% | 87.6% | -0.43% |
| blend | 932,078 | 7.17% | 63.9% | 88.7% | -0.44% |

## Final model (blend) by property type and area

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| blend, D | 324,621 | 7.72% | 60.6% | 86.4% | 0.41% |
| blend, S | 385,043 | 7.2% | 63.8% | 88.7% | -0.23% |
| blend, T | 350,463 | 7.39% | 62.3% | 87.0% | -0.52% |
| blend, F | 197,790 | 9.21% | 53.4% | 80.4% | -2.68% |
| blend, London | 128,521 | 7.95% | 59.5% | 84.9% | -1.16% |
| blend, rest of England and Wales | 1,129,396 | 7.63% | 61.1% | 86.5% | -0.41% |

## Price ranges (final model)

Each estimate gets an 80% range from the spread of errors in the validation months, by property type x sold
before x London (split conformal; `value_ranges.json`). On the test sales 78.4% of prices fell
inside their range; the median range is 35.1% wide (top over bottom). By type: D 78.2% inside, 35.1% wide; S 78.6% inside, 31.6% wide; T 79.4% inside, 34.6% wide; F 76.8% inside, 40.6% wide.

Feature importance: `gbm_importance.png`. Repeat-sales index vs UK HPI: `rsi_vs_hpi.png`, `rsi_summary.json`.
