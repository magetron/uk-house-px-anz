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
| + value, one slope | 4.32% | 0.475 | 0.475 | +0 | +0 | 1: 0.93x, 2: 1.00x, 3: 1.11x, 4+: 1.32x |
| + area and home value apart | 4.32% | 0.425 | 0.475 | +0 | +0 | 1: 0.93x, 2: 1.00x, 3: 1.11x, 4+: 1.32x |
| + own slopes above typical value | 4.32% | 0.425 | 0.475 | +0 | +0 | 1: 0.93x, 2: 1.00x, 3: 1.11x, 4+: 1.32x |

Final model (chosen on half A; a step is kept only if it lowers the error by 0.05 points): **value, one slope**.

## Held-out checks (the other half)

Median error, with the share of groups within 10% in brackets. Each group is one area's homes with a given
number of bedrooms (at least 30 of ours and 30 ONS rents). London districts are those of held-out councils.
Groups per test: 632 / 665 / 665 / 612 / 299.

| Method | ONS bedroom averages, Sep 2026 | ONS bedroom medians, Sep 2026 | ONS bedroom quartiles (lower and upper), Sep 2026 | VOA bedroom medians, 2022-23 | London postcode districts, medians, 2025-26 |
|---|---:|---:|---:|---:|---:|
| Council average, same for every home | 21.42% (27.8%) | 27.74% (27.2%) | 23.04% (24.4%) | 22.89% (24.0%) | 20.27% (29.4%) |
| Council x property type average | 13.31% (44.3%) | 11.8% (40.0%) | 13.62% (39.5%) | 11.24% (42.3%) | 13.06% (35.8%) |
| First version: slope 1.0, fitted to averages only | 3.03% (96.8%) | 3.8% (88.7%) | 9.41% (54.5%) | 5.52% (77.9%) | 6.5% (67.2%) |
| + value, one slope | 2.16% (99.4%) | 2.77% (95.6%) | 3.01% (94.3%) | 4.4% (84.8%) | 4.93% (76.3%) |
| + area and home value apart | 2.19% (99.4%) | 2.72% (95.6%) | 2.94% (94.6%) | 4.45% (85.1%) | 5.21% (76.3%) |
| + own slopes above typical value | 2.19% (99.4%) | 2.72% (95.6%) | 2.94% (94.6%) | 4.45% (85.1%) | 5.21% (76.3%) |

Final model by bedrooms (ONS averages, held-out councils):

| Bedrooms | Groups | Median error | Within 10% |
|---|---:|---:|---:|
| 1 | 158 | +0.6% | 100% |
| 2 | 158 | +1.9% | 100% |
| 3 | 158 | +1.0% | 99% |
| 4+ | 158 | +0.5% | 98% |

## London: gross yield by value

| Value | Rented homes | Median rent / month | Median gross yield |
|---|---:|---:|---:|
| under £300k | 205,671 | £1,539 | 7.8% |
| £300k-500k | 306,553 | £2,024 | 6.3% |
| £500k-750k | 143,688 | £2,595 | 5.3% |
| £750k-1m | 40,112 | £3,229 | 4.6% |
| £1m-2m | 31,355 | £4,078 | 3.9% |
| £2m+ | 7,165 | £5,999 | 2.6% |

## Ten random rented homes

| Where | Home | Value | Rent / month | Gross yield |
|---|---|---:|---:|---:|
| SS0 | Terrace, 3 bed, 87 m² | £332k | £1,422 | 5.1% |
| KT6 | Flat, 2 bed, 35 m² | £261k | £1,466 | 6.7% |
| S2 | Terrace, 3 bed, 78 m² | £118k | £770 | 7.8% |
| UB4 | Terrace, 3 bed, 104 m² | £419k | £1,764 | 5.1% |
| DN32 | Terrace, 3 bed, 84 m² | £69k | £607 | 10.6% |
| B20 | Flat, 2 bed, 66 m² | £101k | £863 | 10.3% |
| OX2 | Flat, 2 bed, 77 m² | £471k | £2,061 | 5.3% |
| BA1 | Flat, 4+ bed, 85 m² | £306k | £2,032 | 8.0% |
| KT1 | Flat, 1 bed, 33 m² | £250k | £1,473 | 7.1% |
| SW11 | Flat, 1 bed, 44 m² | £474k | £2,233 | 5.7% |

Sources: ONS Price Index of Private Rents (monthly, Sep 2026) and its median and quartiles dataset; VOA/ONS
private rental market summary statistics (Oct 2022 to Sep 2023); ONS private rental market in London
(Apr 2025 to Mar 2026). Assumptions: bedrooms = EPC habitable rooms minus one, or minus two for houses with 4+
rooms; a home is let if its latest EPC says so; never-sold flats leasehold, houses freehold; rents depend only on
value and bedrooms (no noise term), so the model's spread of rents within a group is compared directly with ONS quartiles.
Charts: `rent_check.png`, `rent_yield_by_region.png`, `rent_yield_london_by_value.png`.
