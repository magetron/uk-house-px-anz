# Rent model

Rented stock: 3,150,943 homes whose latest EPC (lodged in the last 10 years) says "rented (private)".
Values and rents for September 2026. 99.9% of homes are anchored to their own council's ONS figures, the rest to their region.

Fitted on half the councils' ONS bedroom averages (mean absolute log error on that half):
value only, beta 1.0: 4.491%; value and bedrooms, beta 1.0 with bedroom effects
1: 1.05x, 2: 1.00x, 3: 1.00x, 4+: 1.05x relative to 2 bed: 3.526%.
Final model (chosen on that half only): **value and bedrooms (beta 1.0)**.

## Held-out checks

Median error, with the share of groups within 10% in brackets. Each group is one area's homes with a given
number of bedrooms (at least 30 of ours and 30 ONS rents). Councils used for fitting are excluded,
except in the London test, whose postcode-district figures were never used. Groups per test: 632 / 665 / 612 / 571.

| Method | ONS bedroom averages, Sep 2026 | ONS bedroom medians, Sep 2026 | VOA bedroom medians, 2022-23 | London postcode districts, 2025-26 |
|---|---:|---:|---:|---:|
| Council average, same for every home | 21.42% (27.7%) | 27.74% (27.2%) | 22.89% (24.0%) | 19.55% (28.5%) |
| Council x property type average | 13.31% (44.3%) | 11.8% (40.0%) | 11.24% (42.3%) | 12.81% (37.0%) |
| + shared by value (beta 1.0) | 3.7% (92.7%) | 4.29% (83.6%) | 6.47% (71.4%) | 7.05% (65.0%) |
| + value and bedrooms (beta 1.0) | 3.07% (96.7%) | 3.9% (89.5%) | 5.54% (78.4%) | 6.99% (66.5%) |

Final model by bedrooms (ONS averages, held-out councils):

| Bedrooms | Groups | Median error | Within 10% |
|---|---:|---:|---:|
| 1 | 158 | -0.3% | 97% |
| 2 | 158 | +3.5% | 100% |
| 3 | 158 | -1.3% | 99% |
| 4+ | 158 | -0.7% | 91% |

## Ten random rented homes

| Where | Home | Value | Rent / month | Gross yield |
|---|---|---:|---:|---:|
| PE1 | Flat, 1 bed, 42 m² | £86k | £696 | 9.7% |
| S21 | Terrace, 2 bed, 54 m² | £130k | £633 | 5.8% |
| NG8 | Terrace, 2 bed, 67 m² | £153k | £909 | 7.2% |
| YO11 | Flat, 4+ bed, 129 m² | £127k | £756 | 7.2% |
| RG14 | Flat, 2 bed, 59 m² | £182k | £1,082 | 7.1% |
| BD18 | Terrace, 1 bed, 52 m² | £146k | £927 | 7.6% |
| CT2 | Terrace, 2 bed, 91 m² | £341k | £1,560 | 5.5% |
| S4 | Terrace, 3 bed, 84 m² | £100k | £512 | 6.1% |
| CT1 | Terrace, 3 bed, 94 m² | £251k | £1,149 | 5.5% |
| E4 | Flat, 3 bed, 67 m² | £299k | £1,373 | 5.5% |

Sources: ONS Price Index of Private Rents (monthly, Sep 2026) and its median and quartiles dataset; VOA/ONS
private rental market summary statistics (Oct 2022 to Sep 2023); ONS private rental market in London
(Apr 2025 to Mar 2026). Assumptions: bedrooms = EPC habitable rooms minus one, or minus two for houses with 4+ rooms; a home is let
if its latest EPC says so; never-sold flats leasehold, houses freehold.
Charts: `rent_check.png`, `rent_yield_by_region.png`.
