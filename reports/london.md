# London: national model vs tuned for London

Test: 128,521 London sales, 01/01/2025 to 30/10/2026 (Detached 6,396, Semi 20,933, Terrace 37,529, Flat 63,663). Same train/test split as `results.md`.

| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |
|---|---:|---:|---:|---:|---:|
| National model | 128,521 | 8.22% | 58.1% | 85.0% | -0.87% |
| National + London fine-tune | 128,521 | 8.15% | 58.5% | 85.2% | -0.99% |
| London-only model | 128,521 | 8.08% | 58.9% | 85.4% | -0.75% |
| London-only + postcode & block prices | 128,521 | 8.02% | 59.1% | 84.6% | -0.84% |

Share within 10% by property type:

| Model | Detached | Semi | Terrace | Flat |
|---|---:|---:|---:|---:|
| National model | 52.7% | 63.3% | 63.6% | 53.8% |
| National + London fine-tune | 53.4% | 63.7% | 63.8% | 54.1% |
| London-only model | 53.0% | 64.1% | 64.2% | 54.6% |
| London-only + postcode & block prices | 53.8% | 65.1% | 65.3% | 53.9% |

Top features of the London-only model with postcode and block prices (gain): log_area, te_building, log_prev_adj, total_floor_area, te_postcode, duration, ptype, la_code.
