# Beat360 source data quality report

Generated from the original CSVs in `data/raw` on 2026-12-19.

> This report describes the files as supplied. It does not modify source data, infer outstanding balances,
> assign missing locations, or establish business rules. Date ranges below are source-data coverage,
> not evidence of current activity.

## Dataset overview

| Dataset | File | Rows | Columns |
| --- | --- | --- | --- |
| Outlets | outlets.csv | 820 | 11 |
| Monthly billing | billing-monthly.csv | 2142 | 4 |
| Visit log | visit-log.csv | 5904 | 10 |
| BDMs | bdms.csv | 12 | 5 |

## Actual columns, inferred types, and missing values

### Outlets (`outlets.csv`)

| Column | Pandas-inferred dtype | Missing | Distinct non-missing |
| --- | --- | --- | --- |
| `Outlet Code` | str | 0 | 820 |
| `Outlet Name` | str | 9 | 366 |
| `Type` | str | 0 | 4 |
| `Town` | str | 0 | 40 |
| `Owner Name` | str | 0 | 199 |
| `Phone` | str | 57 | 720 |
| `Onboarded` | str | 0 | 745 |
| `Credit Days` | str | 108 | 6 |
| `Latitude` | float64 | 108 | 692 |
| `Longitude` | float64 | 108 | 690 |
| `Status` | str | 77 | 7 |

### Monthly billing (`billing-monthly.csv`)

| Column | Pandas-inferred dtype | Missing | Distinct non-missing |
| --- | --- | --- | --- |
| `Outlet Code` | str | 0 | 492 |
| `Month` | str | 0 | 6 |
| `Units` | int64 | 0 | 70 |
| `Value` | int64 | 0 | 257 |

### Visit log (`visit-log.csv`)

| Column | Pandas-inferred dtype | Missing | Distinct non-missing |
| --- | --- | --- | --- |
| `Visit ID` | str | 0 | 5904 |
| `BDM Code` | str | 0 | 12 |
| `BDM Name` | str | 0 | 12 |
| `Outlet Code` | str | 0 | 819 |
| `Outlet Name` | str | 231 | 365 |
| `Visit Date` | str | 0 | 183 |
| `Check In` | str | 14 | 491 |
| `Duration (mins)` | float64 | 811 | 9 |
| `Purpose` | str | 534 | 9 |
| `Remarks` | str | 2262 | 8 |

### BDMs (`bdms.csv`)

| Column | Pandas-inferred dtype | Missing | Distinct non-missing |
| --- | --- | --- | --- |
| `BDM Code` | str | 0 | 12 |
| `Name` | str | 0 | 12 |
| `Territory` | str | 0 | 12 |
| `Phone` | str | 1 | 11 |
| `Joined` | str | 0 | 12 |

## Duplicate records and candidate keys

| File | Rows participating in exact duplicate groups | Candidate key checked | Rows participating in key duplicates |
| --- | --- | --- | --- |
| `outlets.csv` | 0 | `Outlet Code` | 0 |
| `billing-monthly.csv` | 0 | `Outlet Code`, `Month` | 0 |
| `visit-log.csv` | 0 | `Visit ID` | 0 |
| `bdms.csv` | 0 | `BDM Code` | 0 |

## Missing values

### `outlets.csv`

| Column | Missing cells |
| --- | --- |
| `Outlet Name` | 9 |
| `Phone` | 57 |
| `Credit Days` | 108 |
| `Latitude` | 108 |
| `Longitude` | 108 |
| `Status` | 77 |

### `billing-monthly.csv`

_None observed._

### `visit-log.csv`

| Column | Missing cells |
| --- | --- |
| `Outlet Name` | 231 |
| `Check In` | 14 |
| `Duration (mins)` | 811 |
| `Purpose` | 534 |
| `Remarks` | 2262 |

### `bdms.csv`

| Column | Missing cells |
| --- | --- |
| `Phone` | 1 |

## Categorical consistency

| Field | Case/whitespace variant groups | Observed variants |
| --- | --- | --- |
| `outlets.csv` / `Town` | 13 | `Thanjavur`, `THANJAVUR`; `Karur`, `KARUR`; `dindigul`, `DINDIGUL`, `Dindigul`; `TRICHY`, `Trichy`, `trichy`; `Tirunelveli`, `TIRUNELVELI`; `Salem`, `SALEM`, `salem`; `Vellore`, `VELLORE`; `COIMBATORE`, `Coimbatore`, `coimbatore`; `Cbe`, `CBE`; `tirupur`, `TIRUPUR`, `Tirupur`; `erode`, `ERODE`, `Erode`; `chennai`, `Chennai`, `CHENNAI`; `MADURAI`, `Madurai`, `madurai` |
| `outlets.csv` / `Status` | 2 | `active`, `ACTIVE`, `Active`; `Dormant`, `dormant` |

## Date formats and date coverage

| Field | Observed formats and counts | Observed source date range | Invalid/unrecognized | Examples |
| --- | --- | --- | --- | --- |
| `outlets.csv` / `Onboarded` | `%d/%m/%Y`: 423, `%Y-%m-%d`: 215, `%d-%b-%y`: 182 | 2019-06-03 through 2025-06-09 | 0 | — |
| `billing-monthly.csv` / `Month` | `%Y-%m`: 2142 | 2026-02 through 2026-07 | 0 | — |
| `visit-log.csv` / `Visit Date` | `%d/%m/%Y`: 4155, `%Y-%m-%d`: 1749 | 2026-05-01 through 2026-07-31 | 0 | — |
| `bdms.csv` / `Joined` | `%Y-%m-%d`: 12 | 2021-01-23 through 2025-04-21 | 0 | — |

## Coordinates

- Both coordinates missing: **108** outlet rows.
- Only one coordinate missing: **0** outlet rows.
- Non-numeric or out-of-range latitude: **0** rows.
- Non-numeric or out-of-range longitude: **0** rows.
- Coordinate range checks use the geographic numeric bounds (latitude −90..90, longitude −180..180);
  these checks do not establish that a coordinate is the outlet's correct location.

## Observed town alias candidates

| Candidate canonical label (not applied) | Observed matching town/territory values |
| --- | --- |
| `Chennai` | `Chennai`, `chennai`, `CHENNAI`, `Madras` |
| `Madurai` | `madurai`, `Madurai`, `MADURAI`, `Mdu` |
| `Coimbatore` | `Cbe`, `CBE`, `COIMBATORE`, `coimbatore`, `Coimbatore` |
| `Thanjavur` | `Tanjore`, `THANJAVUR`, `Thanjavur` |
| `Tirunelveli` | `Nellai`, `TIRUNELVELI`, `Tirunelveli` |
| `Tiruchirappalli` | `Tiruchirappalli`, `trichy`, `Trichy`, `TRICHY` |

Candidate groups are reported only when at least two listed spellings occur in the data. They are not rewritten or treated as a confirmed business-approved normalization.

## Monthly billing coverage

- Observed billing month range: **2026-02 through 2026-07**.
- Rows with parseable month values: **2142** of **2142**.
- Distinct months represented: **6**; months with no rows inside the range: none.
- Distinct outlets billed: **492**.

| Month | Rows | Distinct outlets |
| --- | --- | --- |
| `2026-02` | 466 | 466 |
| `2026-03` | 421 | 421 |
| `2026-04` | 362 | 362 |
| `2026-05` | 322 | 322 |
| `2026-06` | 286 | 286 |
| `2026-07` | 285 | 285 |

## Outlet-to-BDM territory comparison

- Outlet rows with a town matching at least one BDM territory after applying the **candidate alias groups**: **798 of 820**.
- This compares town/territory labels only. The CSVs contain no explicit outlet-to-BDM assignment field; a territory label match is not proof of an assigned representative.

| Observed outlet town | Outlet rows | Matching BDM territory label(s) | BDMs in matched territory group |
| --- | --- | --- | --- |
| `CBE` | 16 | `Coimbatore` | 1 |
| `CHENNAI` | 16 | `Chennai` | 1 |
| `COIMBATORE` | 25 | `Coimbatore` | 1 |
| `Cbe` | 14 | `Coimbatore` | 1 |
| `Chennai` | 12 | `Chennai` | 1 |
| `Coimbatore` | 12 | `Coimbatore` | 1 |
| `DINDIGUL` | 16 | `Dindigul` | 1 |
| `Dindigul` | 24 | `Dindigul` | 1 |
| `ERODE` | 23 | `Erode` | 1 |
| `Erode` | 26 | `Erode` | 1 |
| `KARUR` | 45 | `Karur` | 1 |
| `Karur` | 36 | `Karur` | 1 |
| `MADURAI` | 13 | `Madurai` | 1 |
| `Madras` | 14 | `Chennai` | 1 |
| `Madurai` | 19 | `Madurai` | 1 |
| `Mdu` | 16 | `Madurai` | 1 |
| `Nellai` | 19 | `Tirunelveli` | 1 |
| `SALEM` | 19 | `Salem` | 1 |
| `Salem` | 25 | `Salem` | 1 |
| `THANJAVUR` | 13 | `Thanjavur` | 1 |
| `TIRUNELVELI` | 27 | `Tirunelveli` | 1 |
| `TIRUPUR` | 13 | `Tirupur` | 1 |
| `TRICHY` | 10 | `Trichy` | 1 |
| `Tanjore` | 16 | `Thanjavur` | 1 |
| `Thanjavur` | 22 | `Thanjavur` | 1 |
| `Tiruchirappalli` | 16 | `Trichy` | 1 |
| `Tirunelveli` | 20 | `Tirunelveli` | 1 |
| `Tirupur` | 11 | `Tirupur` | 1 |
| `Trichy` | 20 | `Trichy` | 1 |
| `VELLORE` | 41 | `Vellore` | 1 |
| `Vellore` | 39 | `Vellore` | 1 |
| `chennai` | 19 | `Chennai` | 1 |
| `coimbatore` | 18 | `Coimbatore` | 1 |
| `dindigul` | 24 | `Dindigul` | 1 |
| `erode` | 21 | `Erode` | 1 |
| `madurai` | 19 | `Madurai` | 1 |
| `salem` | 23 | `Salem` | 1 |
| `tirupur` | 9 | `Tirupur` | 1 |
| `trichy` | 27 | `Trichy` | 1 |

Outlet towns with no matching BDM territory label:
| Observed outlet town | Outlet rows |
| --- | --- |
| `Tiruppur` | 22 |

## Referential integrity

| Relationship | Rows with missing parent code | Unmatched code examples |
| --- | --- | --- |
| Billing → outlets | 0 | — |
| Visits → outlets | 0 | — |
| Visits → BDMs | 0 | — |

- Visit BDM names differing from the BDM master name for the same code (case-insensitive comparison): **0** rows.
- Visit outlet names differing from the outlet master name for the same code (case-insensitive comparison): **0** rows.

## Interpretation limits

- CSV fields are profiled as supplied; no blank values are filled and no source rows are normalized.
- Candidate alias mapping is a reporting aid only, not a confirmed territory or identity rule.
- Referential checks validate codes against the supplied master files; they do not prove that the linked event or billing record is otherwise valid.
- The report's generation date is metadata only. Operational activity dates come from the source columns and coverage above.
