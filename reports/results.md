# Results

Train: matched sales from 2015-01-01 to the cutoff (8,000,000 rows, sampled if over 8,000,000; plus 215,802 validation rows in the last 3 months).
Test: every matched standard sale from 2025-01-01 (1,257,917 sales, 01/01/2025 to 30/10/2026).
Scored on the actual sale price. MdAPE = median absolute percentage error; "within 10%" = share of estimates within 10% of the sale price.

## All test sales

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| prev_sale_index | 931,073 | 10.02% | 49.9% | 75.2% | 0.5% |
| comparables | 1,257,917 | 13.07% | 39.9% | 67.9% | 1.46% |
| hedonic_ridge | 1,257,917 | 11.52% | 44.4% | 73.6% | -0.57% |
| gbm | 1,257,917 | 8.04% | 58.9% | 84.9% | -0.24% |

`prev_sale_index` only covers properties that sold before, so compare it on the subset below.

## Test sales of properties that sold before

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| prev_sale_index | 931,073 | 10.02% | 49.9% | 75.2% | 0.5% |
| comparables | 932,078 | 12.94% | 40.1% | 68.7% | 0.58% |
| hedonic_ridge | 932,078 | 11.35% | 44.9% | 74.6% | -1.65% |
| gbm | 932,078 | 7.54% | 61.7% | 87.2% | -0.17% |

## LightGBM by property type and area

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| gbm, D | 324,621 | 8.02% | 59.0% | 85.1% | 0.6% |
| gbm, S | 385,043 | 7.6% | 61.4% | 87.1% | 0.01% |
| gbm, T | 350,463 | 7.83% | 59.9% | 85.3% | -0.3% |
| gbm, F | 197,790 | 9.48% | 52.1% | 79.9% | -2.29% |
| gbm, London | 128,521 | 8.24% | 58.0% | 85.0% | -0.96% |
| gbm, rest of England and Wales | 1,129,396 | 8.02% | 59.0% | 84.9% | -0.16% |

Feature importance: `gbm_importance.png`. Repeat-sales index vs UK HPI: `rsi_vs_hpi.png`, `rsi_summary.json`.
