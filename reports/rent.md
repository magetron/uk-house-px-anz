# Rent model

Rented stock: 3,150,943 homes whose latest EPC (lodged in the last 10 years) says "rented (private)".
Values and rents for September 2026. 99.9% of homes are anchored to their own council's ONS figures, the rest to their region.

## Fit (half the councils)

Each council x property type's ONS geometric mean rent is shared out by value and bedrooms. Value is split into
the area's price level (rented homes of the same type in the postcode district) and the home's difference from
it. The slopes are fitted to ONS bedroom averages, ONS bedroom quartiles and London postcode-district quartiles
in half the councils (mean absolute log error, each source weighted equally). A slope of 1 means rent rises in
step with value (same yield); below 1, dearer homes get lower yields.

| Model | Half A error | Area slope | Home slope | Extra area slope above typical | Extra home slope above typical | Bedrooms vs 2 bed |
|---|---:|---:|---:|---:|---:|---|
| + value, one slope | 4.39% | 0.5 | 0.5 | +0 | +0 | 1: 0.95x, 2: 1.00x, 3: 1.11x, 4+: 1.32x |
| + area and home value apart | 4.36% | 0.425 | 0.525 | +0 | +0 | 1: 0.95x, 2: 1.00x, 3: 1.11x, 4+: 1.32x |
| + own slopes above typical value | 4.36% | 0.45 | 0.525 | -0.05 | +0 | 1: 0.95x, 2: 1.00x, 3: 1.11x, 4+: 1.32x |

Final model (chosen on half A; a step is kept only if it lowers the error by 0.05 points): **value, one slope**.

## Held-out checks (the other half)

Median error, with the share of groups within 10% in brackets. Each group is one area's homes with a given
number of bedrooms (at least 30 of ours and 30 ONS rents). London districts are those of held-out councils.
Groups per test: 632 / 665 / 665 / 612 / 299.

| Method | ONS bedroom averages, Sep 2026 | ONS bedroom medians, Sep 2026 | ONS bedroom quartiles (lower and upper), Sep 2026 | VOA bedroom medians, 2022-23 | London postcode districts, medians, 2025-26 |
|---|---:|---:|---:|---:|---:|
| Council average, same for every home | 21.42% (27.8%) | 27.74% (27.2%) | 23.04% (24.4%) | 22.89% (24.0%) | 20.27% (29.4%) |
| Council x property type average | 13.31% (44.3%) | 11.8% (40.0%) | 13.62% (39.5%) | 11.24% (42.3%) | 13.06% (35.8%) |
| First version: slope 1.0, fitted to averages only | 2.95% (96.7%) | 3.73% (88.9%) | 9.09% (54.7%) | 5.66% (77.5%) | 6.49% (67.6%) |
| + value, one slope | 2.11% (99.2%) | 2.78% (95.2%) | 3.12% (92.8%) | 4.23% (86.8%) | 4.68% (76.9%) |
| + area and home value apart | 2.13% (98.9%) | 2.76% (94.7%) | 3.05% (92.6%) | 4.32% (86.6%) | 4.79% (77.3%) |
| + own slopes above typical value | 2.14% (98.9%) | 2.75% (94.7%) | 3.05% (92.5%) | 4.29% (86.6%) | 4.91% (77.3%) |

Final model by bedrooms (ONS averages, held-out councils):

| Bedrooms | Groups | Median error | Within 10% |
|---|---:|---:|---:|
| 1 | 158 | +1.4% | 100% |
| 2 | 158 | +1.4% | 100% |
| 3 | 158 | +0.9% | 99% |
| 4+ | 158 | +1.1% | 97% |

## London: gross yield by value

| Value | Rented homes | Median rent / month | Median gross yield |
|---|---:|---:|---:|
| under £300k | 211,232 | £1,536 | 7.9% |
| £300k-500k | 303,257 | £2,033 | 6.4% |
| £500k-750k | 142,395 | £2,609 | 5.3% |
| £750k-1m | 39,370 | £3,264 | 4.6% |
| £1m-2m | 30,968 | £4,138 | 3.9% |
| £2m+ | 7,322 | £6,166 | 2.7% |

## Ten random rented homes

| Where | Home | Value | Rent / month | Gross yield |
|---|---|---:|---:|---:|
| NW3 | Flat, studio, 26 m² | £283k | £1,680 | 7.1% |
| MK10 | Flat, 1 bed, 42 m² | £152k | £1,064 | 8.4% |
| PO19 | Detached, 2 bed, 74 m² | £412k | £1,258 | 3.7% |
| SW15 | Flat, 2 bed, 74 m² | £437k | £2,313 | 6.3% |
| WV13 | Terrace, 2 bed, 49 m² | £139k | £801 | 6.9% |
| PO12 | Terrace, 2 bed, 66 m² | £200k | £1,047 | 6.3% |
| CH62 | Semi, 3 bed, 79 m² | £245k | £1,054 | 5.2% |
| EX34 | Terrace, 4+ bed, 180 m² | £353k | £1,393 | 4.7% |
| NG4 | Semi, 3 bed, 86 m² | £212k | £987 | 5.6% |
| B67 | Terrace, 2 bed, 78 m² | £208k | £946 | 5.5% |

Sources: ONS Price Index of Private Rents (monthly, Sep 2026) and its median and quartiles dataset; VOA/ONS
private rental market summary statistics (Oct 2022 to Sep 2023); ONS private rental market in London
(Apr 2025 to Mar 2026). Assumptions: bedrooms = EPC habitable rooms minus one, or minus two for houses with 4+
rooms; a home is let if its latest EPC says so; never-sold flats leasehold, houses freehold; rents depend only on
value and bedrooms (no noise term), so the model's spread of rents within a group is compared directly with ONS quartiles.
Charts: `rent_check.png`, `rent_yield_by_region.png`, `rent_yield_london_by_value.png`.
