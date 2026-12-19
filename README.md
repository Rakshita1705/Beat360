# Beat360

A BDM-first field sales and outlet management MVP for an iPhone distributor in Tamil Nadu. Beat360 helps field staff decide which outlets to visit, prepare for owner conversations, record outcomes and track commitments. Management can review coverage and visit evidence without treating historical logs as verified activity.

## Run the application

## Live Demo

[Click here to access Beat360](https://beat360.onrender.com)

The application is hosted on Render's free tier.
The first request after inactivity may take longer.
Newly recorded visits and follow-ups may be lost
when the hosting instance restarts or redeploys.

### Docker (one command)

With Docker and Docker Compose installed, run from the repository root:

```sh
docker compose up --build
```

Open http://localhost:8000. A named volume is configured to preserve SQLite data. Docker execution has not been verified locally.

### Local Python alternative

Python 3.12 is recommended. From the repository root:

```sh
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000. The app creates its database and imports the supplied CSVs automatically when the outlet master is empty. No API keys are required. For Windows, an optional virtual environment can be created with `py -3.12 -m venv .venv`; use `.venv\Scripts\python.exe` instead of `python` in the commands above.

## Using Beat360

1. Select a BDM from the navigation dropdown and click View.
2. Open the weekly beat plan to see ranked outlets and the reasons for each recommendation.
3. Open an outlet to review billing history and recorded visits.
4. Start a visit manually or use the outlet's static QR link. Allow location access or enter an exception note if unavailable.
5. Complete the five-item checklist, record feedback, barriers, collection and proposed order, and enter an agreed action and due date if a follow-up is needed.
6. Check out, then open Follow-ups to review or complete commitments.
7. Open Management to review billing coverage, historical visits, new field activity and follow-ups.

Use fictional inputs when demonstrating the application.

## Architecture

A single FastAPI server renders Jinja2 templates using Bootstrap and vanilla JavaScript. Pandas handles CSV ingestion, SQLite stores data, Chart.js displays charts, and the qrcode library generates outlet-specific QR links. Browser geolocation supplies location and accuracy; the server calculates distance. No LLM or paid API is required at runtime.

| Path | Purpose |
| --- | --- |
| `app/main.py` | Pages, API routes and visit workflow |
| `app/database.py` | SQLite schema, connections and migrations |
| `app/workflow.py` | Recommendation, checklist and distance helpers |
| `app/templates/` | Responsive UI |
| `scripts/` | Data profiling and import |
| `data/raw/` | Supplied synthetic CSVs |
| `docs/` | Data quality and foundation reports |
| `tests/` | Automated tests |

## Data and assumptions

| Source | Records |
| --- | ---: |
| Outlet master | 820 |
| Monthly billing (Feb–Jul 2026) | 2,142 |
| Historical visits (May–Jul 2026) | 5,904 |
| BDM master | 12 |

- Town aliases, date formats and categorical variants are normalized; useful original values are retained. Raw CSVs are not rewritten.
- Outlet assignment uses unique normalized town/territory matches. The 22 unmatched Tiruppur outlets remain unassigned; 108 outlets lack coordinates.
- Missing billing is not assumed to be zero sales. Billing does not establish outstanding balances. Collections and proposed orders are manually recorded, not integrated with accounting.
- Historical logs are unverified and stored separately from new field visits.
- Checklist templates are assumptions, not approved company policy. Four outlet types have tailored prompts covering sales, barriers, support, collections and next orders, with at most five items.

## Recommendation and verification logic

The weekly beat is a ranked recommendation list, not an optimized travel route. It includes up to 25 outlets; the home page previews five. Ranking counts attention signals: missing latest-month billing, month-on-month decline where comparable, no billing record in the latest three months, and no recorded visit or a visit at least 30 days old. Ties favor higher known six-month billing, then longer visit gaps, then outlet code. Billing uses the latest source month; visit age uses the latest recorded activity or billing month-end, whichever is later.

Check-in and check-out timestamps are server-recorded. Haversine distance is compared with a configurable 100-metre threshold (`BEAT360_PROXIMITY_THRESHOLD_METERS`). Location accuracy is recorded but does not adjust the threshold. Missing GPS or outlet coordinates do not block the workflow. QR links identify an outlet separately from location; they are static and copyable, and the identification method is client-reported. Neither signal proves physical presence or a meaningful conversation, especially for adjacent outlets. Checklist responses and outcomes are self-reported. Duplicate submissions are guarded and outlet assignment is checked server-side.

## Testing

```sh
python -m pytest -q
```

22 tests passed in the development environment and in an independent review of the submitted source. Coverage includes imports, API responses, recommendation and visit workflows, and management reporting. Fresh-database startup and core page responses were also checked during review. Docker runtime and live hosting must be verified separately.

## Limitations and next steps

This is a synthetic-data demonstration, not a production deployment. BDM selection is a demo role switch, not authentication; anyone with access can view or change demo records. Do not enter real customer, payment or personal location information. Browser GPS requires permission and normally HTTPS outside localhost. Charts and styling rely on external CDN resources. Free Render hosting can sleep and reset its ephemeral SQLite storage; the source data is restored on startup but new visits and follow-ups may be lost. Local SQLite and the configured Docker volume provide persistence.

Next steps would be authentication and role-based access, validated outlet ownership and checklist policies, stronger outlet-specific verification (such as owner confirmation), persistent hosted storage, offline support, accounting integration and practical route planning. These were deliberately left out to keep the MVP small and usable.
