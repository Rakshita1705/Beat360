# Beat360 Phase 2 summary

## Scope delivered

Phase 2 adds the data-import, SQLite, and backend foundation only. It does not add
the application dashboard, visit-entry UI, authentication, QR scanning, priority
logic, or other planned product workflows.

- `scripts/import_data.py` reads the four CSVs with phone/code values kept as
  strings, validates their expected record counts, cleans observed formats, and
  imports them into SQLite.
- `app/database.py` creates the six tables and enables SQLite foreign-key
  enforcement on every connection.
- `app/main.py` provides a Jinja2 home page and basic read-only JSON endpoints.
- `tests/` covers observed cleaning cases, database counts and foreign keys,
  repeat-import safety, and API responses.

## Current database counts

The database generated at `data/beat360.sqlite` contains:

| Table | Rows |
| --- | ---: |
| `bdms` | 12 |
| `outlets` | 820 |
| `monthly_billing` | 2,142 |
| `historical_visits` | 5,904 |
| `field_visits` | 0 |
| `follow_ups` | 0 |

The imported source counts match the expected counts: **no source records were
dropped**. The importer fails with an explicit discrepancy message if a file is
missing required columns, has a count different from the observed Phase 1
baseline, contains an invalid required value, or violates a foreign key.

## Cleaning and mapping decisions

- Database columns use snake_case; source values are retained in original-value
  columns for dates, towns, BDM territories, outlet statuses, credit terms,
  visit purposes, and source names in historical visit records.
- Town/territory matching applies the observed aliases: Madras/Chennai,
  Mdu/Madurai, CBE/Coimbatore, Tanjore/Thanjavur, Nellai/Tirunelveli, and
  Tiruchirappalli/Trichy. Territory assignment is made only when the normalized
  territory maps uniquely to a BDM.
- `Tiruppur` is not normalized to `Tirupur`: all **22 Tiruppur outlets remain
  unassigned**, as requested.
- Observed case variants of `Active` and `Dormant` are normalized. The source's
  `Hold` and `Inactive` values remain distinct. Blank statuses remain NULL.
- Observed purpose variants `routine`/`Routine visit` and
  `followup`/`Follow up` are normalized. Other observed purpose labels are
  retained in a consistent title-cased form, with original values preserved.
- ISO, day/month/year, and abbreviated English-month dates are stored as ISO
  dates; billing month values remain `YYYY-MM`.
- Missing coordinates and other blank source values remain NULL. Credit days
  are numeric only when explicit (including an explicit `0`); `COD` is retained
  as a term with unknown numeric days, and blank terms remain NULL.
- Monetary fields are nullable. No outstanding balance or collection amount is
  derived from billing history.
- Verification and follow-up status columns have no invented allowed values or
  defaults. Historical visits are stored separately from future field visits.

## Database and endpoints

The schema has `bdms`, `outlets`, `monthly_billing`, `historical_visits`,
`field_visits`, and `follow_ups`. New field visits have fields for timestamps,
location and accuracy, verification status, checklist JSON, owner feedback,
collection amount, and proposed order. Follow-ups can refer to either a
historical visit or a new field visit and have an outlet, BDM, agreed action,
due date, and status.

Available GET routes:

- `/health`
- `/api/bdms`
- `/api/outlets` (optional `?bdm_code=BDM001`)
- `/api/outlets/{outlet_code}`
- `/api/outlets/{outlet_code}/billing`
- `/api/outlets/{outlet_code}/visits` (returns historical and new visits
  separately)

The database also has indexes for common outlet, visit, billing, and follow-up
lookups. The generated SQLite database is ignored by Git.

## Verification

Commands run successfully:

```powershell
& .\.venv\Scripts\python.exe scripts\import_data.py
& .\.venv\Scripts\python.exe -m pytest -q
```

The test suite result is **14 passed**. It verifies source table counts,
foreign-key enforcement, NULL handling for missing coordinates and unknown
credit terms, the 22 unassigned Tiruppur outlets, and that rerunning the import
does not duplicate historical rows or remove a seeded field visit/follow-up.
The source CSVs remain unchanged.

## Remaining data limitations

- Phase 1 found 108 outlets with both coordinates missing; they remain NULL.
- The 22 `Tiruppur` outlets have no matching BDM territory after applying the
  inspected aliases and remain unassigned.
- Outlet name, phone, status, credit-term, visit-purpose, and historical visit
  fields contain blanks as recorded in the Phase 1 report. No values were
  fabricated.
- There is no direct outlet-to-BDM assignment in the source files; mapped BDMs
  are based solely on a unique normalized town/territory match.
- Billing and visit dates are historical source coverage (billing:
  February-July 2026; visits: May-July 2026), not a claim of current activity.

## Run locally on Windows PowerShell

From `D:\Beat360`, install dependencies, import the source data, and start the
single FastAPI application:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe scripts\import_data.py
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/` for the home page and
`http://127.0.0.1:8000/docs` for the generated API documentation. Run tests
with:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
```
