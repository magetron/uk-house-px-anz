# London: national model vs tuned for London

Test: 128,521 London sales, 01/01/2025 to 30/10/2026 (Detached 6,396, Semi 20,933, Terrace 37,529, Flat 63,663). Same train/test split as `results.md`.

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| National model | 128,521 | 8.05% | 58.8% | 84.5% | -1.22% |
| National + London fine-tune | 128,521 | 8.04% | 58.9% | 84.6% | -1.22% |
| London-only model | 128,521 | 8.06% | 59.0% | 85.4% | -0.78% |
| London-only + postcode & block prices | 128,521 | 7.96% | 59.5% | 84.9% | -0.98% |

Share within 10% by property type:

| Model | Detached | Semi | Terrace | Flat |
|---|---:|---:|---:|---:|
| National model | 53.7% | 64.7% | 64.9% | 53.8% |
| National + London fine-tune | 54.1% | 64.8% | 65.1% | 53.8% |
| London-only model | 53.7% | 64.3% | 64.4% | 54.5% |
| London-only + postcode & block prices | 54.6% | 65.5% | 65.9% | 54.2% |

Top features of the London-only model with postcode and block prices (gain): log_area, te_building, log_prev_adj, total_floor_area, te_postcode, duration, te_sector_ptype, ptype.
