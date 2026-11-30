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
| + value, one slope | 4.34% | 0.475 | 0.475 | +0 | +0 | 1: 0.93x, 2: 1.00x, 3: 1.11x, 4+: 1.32x |
| + area and home value apart | 4.34% | 0.45 | 0.475 | +0 | +0 | 1: 0.93x, 2: 1.00x, 3: 1.11x, 4+: 1.32x |
| + own slopes above typical value | 4.34% | 0.45 | 0.475 | -0.025 | +0 | 1: 0.93x, 2: 1.00x, 3: 1.11x, 4+: 1.32x |

Final model (chosen on half A; a step is kept only if it lowers the error by 0.05 points): **value, one slope**.

## Held-out checks (the other half)

Median error, with the share of groups within 10% in brackets. Each group is one area's homes with a given
number of bedrooms (at least 30 of ours and 30 ONS rents). London districts are those of held-out councils.
Groups per test: 632 / 665 / 665 / 612 / 299.

| Method | ONS bedroom averages, Sep 2026 | ONS bedroom medians, Sep 2026 | ONS bedroom quartiles (lower and upper), Sep 2026 | VOA bedroom medians, 2022-23 | London postcode districts, medians, 2025-26 |
|---|---:|---:|---:|---:|---:|
| Council average, same for every home | 21.42% (27.8%) | 27.74% (27.2%) | 23.04% (24.4%) | 22.89% (24.0%) | 20.27% (29.4%) |
| Council x property type average | 13.31% (44.3%) | 11.8% (40.0%) | 13.62% (39.5%) | 11.24% (42.3%) | 13.06% (35.8%) |
| First version: slope 1.0, fitted to averages only | 3.08% (96.5%) | 3.85% (89.3%) | 8.77% (57.7%) | 5.56% (78.3%) | 6.84% (67.6%) |
| + value, one slope | 2.17% (99.1%) | 2.71% (94.9%) | 2.93% (93.9%) | 4.43% (85.5%) | 5.0% (77.3%) |
| + area and home value apart | 2.16% (99.1%) | 2.68% (95.0%) | 2.88% (94.0%) | 4.38% (85.5%) | 5.13% (76.9%) |
| + own slopes above typical value | 2.14% (99.1%) | 2.68% (95.2%) | 2.82% (94.1%) | 4.37% (85.1%) | 5.36% (76.9%) |

Final model by bedrooms (ONS averages, held-out councils):

| Bedrooms | Groups | Median error | Within 10% |
|---|---:|---:|---:|
| 1 | 158 | +0.5% | 99% |
| 2 | 158 | +2.0% | 100% |
| 3 | 158 | +0.9% | 99% |
| 4+ | 158 | +0.6% | 97% |

## London: gross yield by value

| Value | Rented homes | Median rent / month | Median gross yield |
|---|---:|---:|---:|
| under £300k | 200,071 | £1,534 | 7.8% |
| £300k-500k | 309,374 | £2,018 | 6.3% |
| £500k-750k | 145,707 | £2,583 | 5.3% |
| £750k-1m | 40,175 | £3,207 | 4.5% |
| £1m-2m | 31,942 | £4,073 | 3.8% |
| £2m+ | 7,275 | £6,047 | 2.7% |

## Ten random rented homes

| Where | Home | Value | Rent / month | Gross yield |
|---|---|---:|---:|---:|
| BH4 | Flat, 1 bed, 36 m² | £139k | £939 | 8.1% |
| TQ4 | Flat, 2 bed, 63 m² | £108k | £744 | 8.2% |
| CR4 | Terrace, 3 bed, 91 m² | £511k | £2,285 | 5.4% |
| GL12 | Detached, 1 bed, 32 m² | £407k | £1,486 | 4.4% |
| ST6 | Terrace, 2 bed, 58 m² | £105k | £711 | 8.1% |
| NW4 | Semi, 4+ bed, 156 m² | £867k | £3,243 | 4.5% |
| CM3 | Detached, 3 bed, 108 m² | £533k | £1,899 | 4.3% |
| BN1 | Flat, 2 bed, 66 m² | £354k | £1,625 | 5.5% |
| NE8 | Flat, 2 bed, 69 m² | £111k | £781 | 8.4% |
| WD18 | Flat, 2 bed, 68 m² | £320k | £1,672 | 6.3% |

Sources: ONS Price Index of Private Rents (monthly, Sep 2026) and its median and quartiles dataset; VOA/ONS
private rental market summary statistics (Oct 2022 to Sep 2023); ONS private rental market in London
(Apr 2025 to Mar 2026). Assumptions: bedrooms = EPC habitable rooms minus one, or minus two for houses with 4+
rooms; a home is let if its latest EPC says so; never-sold flats leasehold, houses freehold; rents depend only on
value and bedrooms (no noise term), so the model's spread of rents within a group is compared directly with ONS quartiles.
Charts: `rent_check.png`, `rent_yield_by_region.png`, `rent_yield_london_by_value.png`.
