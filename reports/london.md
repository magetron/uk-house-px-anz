# London: national model vs tuned for London

Test: 128,521 London sales, 01/01/2025 to 30/10/2026 (Detached 6,396, Semi 20,933, Terrace 37,529, Flat 63,663). Same train/test split as `results.md`.

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| National model | 128,521 | 8.05% | 58.9% | 84.5% | -1.06% |
| National + London fine-tune | 128,521 | 8.04% | 59.0% | 84.5% | -1.05% |
| London-only model | 128,521 | 8.0% | 59.2% | 85.6% | -0.84% |
| London-only + postcode & block prices | 128,521 | 7.93% | 59.6% | 85.0% | -0.92% |

Share within 10% by property type:

| Model | Detached | Semi | Terrace | Flat |
|---|---:|---:|---:|---:|
| National model | 54.1% | 65.2% | 65.0% | 53.7% |
| National + London fine-tune | 54.2% | 65.3% | 65.2% | 53.8% |
| London-only model | 53.6% | 64.4% | 64.6% | 54.8% |
| London-only + postcode & block prices | 54.0% | 65.7% | 66.0% | 54.3% |

Top features of the London-only model with postcode and block prices (gain): log_area, te_building, log_prev_adj, total_floor_area, te_postcode, duration, te_sector_ptype, la_code.
