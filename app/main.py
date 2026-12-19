"""Beat360 BDM home, outlet, visit, and follow-up workflows."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from io import BytesIO
import json
import math
from pathlib import Path
import sqlite3
from typing import Any, Iterator
from urllib.parse import urlencode
from uuid import uuid4

import qrcode
import qrcode.image.svg
from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app.database import DEFAULT_DATABASE_PATH, connect_database, initialize_database
from app.workflow import (
    MAX_WEEKLY_RECOMMENDATIONS,
    PROXIMITY_THRESHOLD_METERS,
    build_recommendations,
    checklist_for_type,
    haversine_distance_m,
    month_shift,
)
from scripts.import_data import import_data


ROOT = Path(__file__).resolve().parents[1]
templates = Jinja2Templates(directory=str(ROOT / "app" / "templates"))
CHECKLIST_RESPONSES = {"completed", "not_applicable", "not_discussed"}
OUTLET_TYPE_LABELS = {
    "completed": "Completed",
    "not_applicable": "Not applicable",
    "not_discussed": "Not discussed",
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database(DEFAULT_DATABASE_PATH)
    connection = connect_database(DEFAULT_DATABASE_PATH)
    try:
        outlet_count = connection.execute(
            "SELECT count(*) FROM outlets"
        ).fetchone()[0]
    finally:
        connection.close()
    if outlet_count == 0:
        import_data(database_path=DEFAULT_DATABASE_PATH)
    yield


app = FastAPI(title="Beat360", version="0.3.0", lifespan=lifespan)


def get_connection() -> Iterator[sqlite3.Connection]:
    connection = connect_database(DEFAULT_DATABASE_PATH)
    try:
        yield connection
    finally:
        connection.close()


def rows_as_dicts(rows: list[sqlite3.Row]) -> list[dict[str, object]]:
    return [dict(row) for row in rows]


def _all_bdms(connection: sqlite3.Connection) -> list[dict[str, object]]:
    return rows_as_dicts(
        connection.execute(
            "SELECT bdm_code, name, territory FROM bdms ORDER BY name"
        ).fetchall()
    )


def _selected_bdm(
    connection: sqlite3.Connection,
    bdm_code: str | None,
) -> sqlite3.Row:
    if bdm_code:
        row = connection.execute(
            "SELECT bdm_code, name, territory FROM bdms WHERE bdm_code = ?",
            (bdm_code,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="BDM not found")
        return row
    row = connection.execute(
        "SELECT bdm_code, name, territory FROM bdms ORDER BY bdm_code LIMIT 1"
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=503, detail="No BDM data is available")
    return row


def _render(
    request: Request,
    template_name: str,
    title: str,
    connection: sqlite3.Connection,
    bdm_code: str | None,
    **context: Any,
) -> HTMLResponse:
    bdms = _all_bdms(connection)
    selected = None
    if bdm_code:
        selected = _selected_bdm(connection, bdm_code)
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context={
            "title": title,
            "bdms": bdms,
            "selected_bdm": dict(selected) if selected else None,
            "bdm_code": selected["bdm_code"] if selected else "",
            "proximity_threshold_meters": PROXIMITY_THRESHOLD_METERS,
            **context,
        },
    )


def _require_assigned_outlet(
    connection: sqlite3.Connection,
    outlet_code: str,
    bdm_code: str,
) -> sqlite3.Row:
    outlet = connection.execute(
        "SELECT * FROM outlets WHERE outlet_code = ?",
        (outlet_code,),
    ).fetchone()
    if outlet is None:
        raise HTTPException(status_code=404, detail="Outlet not found")
    if outlet["bdm_code"] != bdm_code:
        raise HTTPException(status_code=403, detail="Outlet is not assigned to this BDM")
    return outlet


def _billing_context(
    connection: sqlite3.Connection,
    outlet_code: str,
) -> dict[str, Any]:
    latest_row = connection.execute(
        "SELECT MAX(month) AS latest_month FROM monthly_billing"
    ).fetchone()
    latest_month = latest_row["latest_month"] if latest_row else None
    previous_month = month_shift(latest_month, -1) if latest_month else None
    billing_rows = connection.execute(
        """
        SELECT month, value FROM monthly_billing
        WHERE outlet_code = ? ORDER BY month
        """,
        (outlet_code,),
    ).fetchall()
    values = {row["month"]: row["value"] for row in billing_rows}
    latest_value = values.get(latest_month) if latest_month else None
    previous_value = values.get(previous_month) if previous_month else None
    percentage_change = None
    percentage_note = None
    if latest_month and latest_month not in values:
        percentage_note = "No billing record for the latest dataset month."
    elif latest_value is None:
        percentage_note = "Latest billing amount is unknown."
    elif previous_month and previous_month not in values:
        percentage_note = "No billing record for the previous dataset month."
    elif previous_value is None:
        percentage_note = "Previous billing amount is unknown."
    elif previous_value == 0:
        percentage_note = "Percentage change is unavailable because previous-month value is zero."
    else:
        percentage_change = (latest_value - previous_value) / abs(previous_value) * 100

    month_history = []
    if latest_month:
        for month in (
            month_shift(latest_month, offset)
            for offset in range(-5, 1)
        ):
            month_history.append(
                {
                    "month": month,
                    "value": values.get(month),
                    "has_record": month in values,
                }
            )
    return {
        "latest_month": latest_month,
        "previous_month": previous_month,
        "latest_value": latest_value,
        "latest_has_record": latest_month in values if latest_month else False,
        "previous_value": previous_value,
        "previous_has_record": previous_month in values if previous_month else False,
        "percentage_change": percentage_change,
        "percentage_note": percentage_note,
        "month_history": month_history,
    }


def _recent_visits(
    connection: sqlite3.Connection,
    outlet_code: str,
) -> list[dict[str, object]]:
    rows = connection.execute(
        """
        SELECT * FROM (
            SELECT visit_date AS visit_at, 'Historical log (unverified)' AS visit_type,
                   purpose AS detail, remarks AS notes, NULL AS identification_method,
                   NULL AS verification_status, NULL AS distance_from_outlet_m,
                   visit_id AS source_id
            FROM historical_visits WHERE outlet_code = ?
            UNION ALL
            SELECT checked_in_at AS visit_at, 'New field visit' AS visit_type,
                   agreed_action AS detail, owner_feedback AS notes,
                   identification_method, verification_status,
                   distance_from_outlet_m, CAST(visit_id AS TEXT) AS source_id
            FROM field_visits WHERE outlet_code = ?
        ) ORDER BY visit_at DESC LIMIT 10
        """,
        (outlet_code, outlet_code),
    ).fetchall()
    return rows_as_dicts(rows)


def _optional_float(value: str, field_name: str) -> float | None:
    text = value.strip()
    if not text:
        return None
    try:
        parsed = float(text)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=f"{field_name} must be a number") from error
    if not math.isfinite(parsed):
        raise HTTPException(status_code=400, detail=f"{field_name} must be finite")
    return parsed


def _bounded_text(value: str, field_name: str, maximum_length: int) -> str | None:
    text = value.strip()
    if len(text) > maximum_length:
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} must be {maximum_length} characters or fewer",
        )
    return text or None


def _validate_coordinate(value: float | None, field_name: str, maximum: float) -> None:
    if value is not None and not -maximum <= value <= maximum:
        raise HTTPException(status_code=400, detail=f"{field_name} is out of range")


def _server_timestamp() -> datetime:
    return datetime.now(timezone.utc)


def _iso_timestamp(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _duration_minutes(checked_in_at: str, checked_out_at: str) -> float:
    start = datetime.fromisoformat(checked_in_at)
    end = datetime.fromisoformat(checked_out_at)
    return max(0.0, (end - start).total_seconds() / 60)


def _redirect_with_bdm(path: str, bdm_code: str) -> RedirectResponse:
    return RedirectResponse(
        f"{path}?{urlencode({'bdm_code': bdm_code})}",
        status_code=303,
    )


@app.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    bdm_code: str | None = None,
    connection: sqlite3.Connection = Depends(get_connection),
) -> HTMLResponse:
    selected = _selected_bdm(connection, bdm_code)
    code = selected["bdm_code"]
    assigned_count = connection.execute(
        "SELECT count(*) FROM outlets WHERE bdm_code = ?", (code,)
    ).fetchone()[0]
    pending_count = connection.execute(
        """
        SELECT count(*) FROM follow_ups
        WHERE bdm_code = ? AND lower(COALESCE(status, 'pending')) <> 'completed'
        """,
        (code,),
    ).fetchone()[0]
    plan = build_recommendations(connection, code, limit=5)
    pending = connection.execute(
        """
        SELECT f.follow_up_id, f.agreed_action, f.due_date, o.outlet_name,
               o.outlet_code
        FROM follow_ups f JOIN outlets o ON o.outlet_code = f.outlet_code
        WHERE f.bdm_code = ? AND lower(COALESCE(f.status, 'pending')) <> 'completed'
        ORDER BY f.due_date IS NULL, f.due_date LIMIT 5
        """,
        (code,),
    ).fetchall()
    return _render(
        request,
        "home.html",
        "BDM Home",
        connection,
        code,
        assigned_count=assigned_count,
        pending_count=pending_count,
        recommendations=plan["outlets"],
        plan_reference_date=plan["reference_date"],
        pending_follow_ups=rows_as_dicts(pending),
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/bdms")
def list_bdms(connection: sqlite3.Connection = Depends(get_connection)) -> list[dict[str, object]]:
    rows = connection.execute(
        "SELECT bdm_code, name, territory, phone, joined_date FROM bdms ORDER BY bdm_code"
    ).fetchall()
    return rows_as_dicts(rows)


@app.get("/api/outlets")
def list_outlets(
    bdm_code: str | None = Query(default=None),
    connection: sqlite3.Connection = Depends(get_connection),
) -> list[dict[str, object]]:
    if bdm_code is None:
        rows = connection.execute(
            """
            SELECT outlet_code, outlet_name, outlet_type, town, owner_name, phone,
                   onboarded_date, credit_days, credit_terms, latitude, longitude,
                   status, bdm_code
            FROM outlets ORDER BY outlet_code
            """
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT outlet_code, outlet_name, outlet_type, town, owner_name, phone,
                   onboarded_date, credit_days, credit_terms, latitude, longitude,
                   status, bdm_code
            FROM outlets WHERE bdm_code = ? ORDER BY outlet_code
            """,
            (bdm_code,),
        ).fetchall()
    return rows_as_dicts(rows)


@app.get("/api/outlets/{outlet_code}")
def get_outlet(
    outlet_code: str,
    connection: sqlite3.Connection = Depends(get_connection),
) -> dict[str, object]:
    row = connection.execute(
        """
        SELECT outlet_code, outlet_name, outlet_type, town, town_original, owner_name,
               phone, onboarded_date, credit_days, credit_terms, credit_terms_original,
               latitude, longitude, status, status_original, bdm_code
        FROM outlets WHERE outlet_code = ?
        """,
        (outlet_code,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Outlet not found")
    return dict(row)


@app.get("/api/outlets/{outlet_code}/billing")
def get_outlet_billing(
    outlet_code: str,
    connection: sqlite3.Connection = Depends(get_connection),
) -> list[dict[str, object]]:
    if connection.execute(
        "SELECT 1 FROM outlets WHERE outlet_code = ?", (outlet_code,)
    ).fetchone() is None:
        raise HTTPException(status_code=404, detail="Outlet not found")
    rows = connection.execute(
        """
        SELECT outlet_code, month, units, value
        FROM monthly_billing WHERE outlet_code = ? ORDER BY month
        """,
        (outlet_code,),
    ).fetchall()
    return rows_as_dicts(rows)


@app.get("/api/outlets/{outlet_code}/visits")
def get_outlet_visits(
    outlet_code: str,
    connection: sqlite3.Connection = Depends(get_connection),
) -> dict[str, list[dict[str, object]]]:
    if connection.execute(
        "SELECT 1 FROM outlets WHERE outlet_code = ?", (outlet_code,)
    ).fetchone() is None:
        raise HTTPException(status_code=404, detail="Outlet not found")
    historical = connection.execute(
        """
        SELECT visit_id, bdm_code, bdm_name_original, visit_date, check_in_time,
               duration_mins, purpose, purpose_original, remarks
        FROM historical_visits WHERE outlet_code = ? ORDER BY visit_date, visit_id
        """,
        (outlet_code,),
    ).fetchall()
    field = connection.execute(
        """
        SELECT visit_id, bdm_code, checked_in_at, checked_out_at, latitude, longitude,
               location_accuracy_m, verification_status, checklist_responses,
               owner_feedback, collection_amount, proposed_order
        FROM field_visits WHERE outlet_code = ? ORDER BY checked_in_at, visit_id
        """,
        (outlet_code,),
    ).fetchall()
    return {
        "historical_visits": rows_as_dicts(historical),
        "field_visits": rows_as_dicts(field),
    }


@app.get("/beat-plan", response_class=HTMLResponse)
def beat_plan(
    request: Request,
    bdm_code: str | None = None,
    connection: sqlite3.Connection = Depends(get_connection),
) -> HTMLResponse:
    selected = _selected_bdm(connection, bdm_code)
    plan = build_recommendations(
        connection,
        selected["bdm_code"],
        limit=MAX_WEEKLY_RECOMMENDATIONS,
    )
    return _render(
        request,
        "beat_plan.html",
        "Weekly Beat Plan",
        connection,
        selected["bdm_code"],
        recommendations=plan["outlets"],
        latest_month=plan["latest_month"],
        reference_date=plan["reference_date"],
    )


@app.get("/outlets", response_class=HTMLResponse)
def outlets_page(
    request: Request,
    bdm_code: str | None = None,
    q: str = "",
    status: str = "",
    connection: sqlite3.Connection = Depends(get_connection),
) -> HTMLResponse:
    selected = _selected_bdm(connection, bdm_code)
    conditions = ["bdm_code = ?"]
    parameters: list[object] = [selected["bdm_code"]]
    if q.strip():
        conditions.append("(outlet_code LIKE ? OR outlet_name LIKE ? OR town LIKE ?)")
        search = f"%{q.strip()}%"
        parameters.extend([search, search, search])
    if status:
        conditions.append("status = ?")
        parameters.append(status)
    rows = connection.execute(
        f"""
        SELECT outlet_code, outlet_name, outlet_type, town, status, phone, owner_name
        FROM outlets WHERE {' AND '.join(conditions)}
        ORDER BY outlet_name, outlet_code
        """,
        parameters,
    ).fetchall()
    statuses = connection.execute(
        """
        SELECT DISTINCT status FROM outlets
        WHERE bdm_code = ? AND status IS NOT NULL ORDER BY status
        """,
        (selected["bdm_code"],),
    ).fetchall()
    return _render(
        request,
        "outlets.html",
        "Assigned Outlets",
        connection,
        selected["bdm_code"],
        outlets=rows_as_dicts(rows),
        search=q,
        status_filter=status,
        statuses=[row["status"] for row in statuses],
    )


@app.get("/outlets/{outlet_code}", response_class=HTMLResponse)
def outlet_detail(
    request: Request,
    outlet_code: str,
    bdm_code: str | None = None,
    connection: sqlite3.Connection = Depends(get_connection),
) -> HTMLResponse:
    selected = _selected_bdm(connection, bdm_code)
    outlet = _require_assigned_outlet(connection, outlet_code, selected["bdm_code"])
    billing = _billing_context(connection, outlet_code)
    visits = _recent_visits(connection, outlet_code)
    last_visit = visits[0] if visits else None
    return _render(
        request,
        "outlet_detail.html",
        outlet["outlet_name"] or outlet_code,
        connection,
        selected["bdm_code"],
        outlet=dict(outlet),
        billing=billing,
        recent_visits=visits,
        last_visit=last_visit,
    )


@app.get("/outlets/{outlet_code}/qr.svg")
def outlet_qr(
    request: Request,
    outlet_code: str,
    connection: sqlite3.Connection = Depends(get_connection),
) -> Response:
    exists = connection.execute(
        "SELECT 1 FROM outlets WHERE outlet_code = ?", (outlet_code,)
    ).fetchone()
    if exists is None:
        raise HTTPException(status_code=404, detail="Outlet not found")
    visit_url = request.url_for("new_visit").include_query_params(
        outlet_code=outlet_code,
        identify="qr_scan",
    )
    image = qrcode.make(str(visit_url), image_factory=qrcode.image.svg.SvgPathImage, box_size=6, border=3)
    output = BytesIO()
    image.save(output)
    return Response(content=output.getvalue(), media_type="image/svg+xml")


@app.get("/visits/new", response_class=HTMLResponse, name="new_visit")
def new_visit(
    request: Request,
    bdm_code: str | None = None,
    outlet_code: str | None = None,
    identify: str = "manual",
    connection: sqlite3.Connection = Depends(get_connection),
) -> HTMLResponse:
    if identify not in {"manual", "qr_scan"}:
        raise HTTPException(status_code=400, detail="Unknown outlet identification method")
    if not outlet_code:
        selected = _selected_bdm(connection, bdm_code)
        assigned = connection.execute(
            """
            SELECT outlet_code, outlet_name, town
            FROM outlets WHERE bdm_code = ? ORDER BY outlet_name
            """,
            (selected["bdm_code"],),
        ).fetchall()
        return _render(
            request,
            "visit_start.html",
            "Start a Visit",
            connection,
            selected["bdm_code"],
            assigned_outlets=rows_as_dicts(assigned),
            outlet=None,
            identify="manual",
        )

    outlet_exists = connection.execute(
        "SELECT outlet_code FROM outlets WHERE outlet_code = ?", (outlet_code,)
    ).fetchone()
    if outlet_exists is None:
        raise HTTPException(status_code=404, detail="Outlet not found")
    if not bdm_code:
        return _render(
            request,
            "visit_start.html",
            "Start a Visit",
            connection,
            None,
            assigned_outlets=[],
            outlet={"outlet_code": outlet_code},
            identify=identify,
            choose_bdm=True,
        )
    selected = _selected_bdm(connection, bdm_code)
    outlet = _require_assigned_outlet(connection, outlet_code, selected["bdm_code"])
    return _render(
        request,
        "visit_start.html",
        "Start a Visit",
        connection,
        selected["bdm_code"],
        assigned_outlets=[],
        outlet=dict(outlet),
        identify=identify,
        submission_token=uuid4().hex,
    )


@app.post("/visits/check-in")
def check_in_visit(
    bdm_code: str = Form(...),
    outlet_code: str = Form(...),
    submission_token: str = Form(...),
    identification_method: str = Form(...),
    latitude: str = Form(default=""),
    longitude: str = Form(default=""),
    location_accuracy_m: str = Form(default=""),
    exception_reason: str = Form(default=""),
    connection: sqlite3.Connection = Depends(get_connection),
) -> RedirectResponse:
    if identification_method not in {"manual", "qr_scan"}:
        raise HTTPException(status_code=400, detail="Unknown outlet identification method")
    if len(submission_token) != 32 or any(char not in "0123456789abcdef" for char in submission_token.lower()):
        raise HTTPException(status_code=400, detail="Invalid visit submission token")
    _selected_bdm(connection, bdm_code)
    outlet = _require_assigned_outlet(connection, outlet_code, bdm_code)

    lat = _optional_float(latitude, "Latitude")
    lon = _optional_float(longitude, "Longitude")
    accuracy = _optional_float(location_accuracy_m, "Location accuracy")
    _validate_coordinate(lat, "Latitude", 90)
    _validate_coordinate(lon, "Longitude", 180)
    if accuracy is not None and accuracy < 0:
        raise HTTPException(status_code=400, detail="Location accuracy cannot be negative")
    if lat is None or lon is None:
        lat, lon, accuracy = None, None, None
    exception_note = _bounded_text(exception_reason, "Exception reason", 500)

    distance = None
    if (
        lat is not None
        and lon is not None
        and outlet["latitude"] is not None
        and outlet["longitude"] is not None
    ):
        distance = haversine_distance_m(
            lat, lon, outlet["latitude"], outlet["longitude"]
        )
        verification_status = (
            "within_threshold"
            if distance <= PROXIMITY_THRESHOLD_METERS
            else "outside_threshold"
        )
    else:
        verification_status = "location_unavailable"

    with connection:
        connection.execute(
            """
            INSERT INTO field_visits (
                outlet_code, bdm_code, checked_in_at, latitude, longitude,
                location_accuracy_m, verification_status, identification_method,
                verification_exception_reason, distance_from_outlet_m,
                submission_token
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (submission_token) DO NOTHING
            """,
            (
                outlet_code,
                bdm_code,
                _iso_timestamp(_server_timestamp()),
                lat,
                lon,
                accuracy,
                verification_status,
                identification_method,
                exception_note,
                distance,
                submission_token,
            ),
        )
        visit = connection.execute(
            """
            SELECT visit_id, outlet_code, bdm_code
            FROM field_visits WHERE submission_token = ?
            """,
            (submission_token,),
        ).fetchone()
    if visit is None:
        raise HTTPException(status_code=500, detail="Visit could not be saved")
    if visit["outlet_code"] != outlet_code or visit["bdm_code"] != bdm_code:
        raise HTTPException(status_code=409, detail="Submission token is already in use")
    return _redirect_with_bdm(
        f"/visits/{visit['visit_id']}/outcome",
        bdm_code,
    )


@app.get("/visits/{visit_id}/outcome", response_class=HTMLResponse)
def visit_outcome(
    request: Request,
    visit_id: int,
    bdm_code: str,
    connection: sqlite3.Connection = Depends(get_connection),
) -> HTMLResponse:
    visit = connection.execute(
        """
        SELECT fv.*, o.outlet_name, o.outlet_type, o.town
        FROM field_visits fv JOIN outlets o ON o.outlet_code = fv.outlet_code
        WHERE fv.visit_id = ?
        """,
        (visit_id,),
    ).fetchone()
    if visit is None:
        raise HTTPException(status_code=404, detail="Visit not found")
    _selected_bdm(connection, bdm_code)
    if visit["bdm_code"] != bdm_code:
        raise HTTPException(status_code=403, detail="Visit belongs to another BDM")
    checklist = checklist_for_type(visit["outlet_type"])
    responses = json.loads(visit["checklist_responses"] or "[]")
    follow_up = connection.execute(
        "SELECT * FROM follow_ups WHERE field_visit_id = ? ORDER BY follow_up_id",
        (visit_id,),
    ).fetchall()
    return _render(
        request,
        "visit_outcome.html",
        "Visit Outcome",
        connection,
        bdm_code,
        visit=dict(visit),
        checklist=checklist,
        checklist_responses=responses,
        response_labels=OUTLET_TYPE_LABELS,
        follow_ups=rows_as_dicts(follow_up),
    )


@app.post("/visits/{visit_id}/complete")
def complete_visit(
    visit_id: int,
    bdm_code: str = Form(...),
    checklist_sales_performance: str = Form(...),
    checklist_business_barriers: str = Form(...),
    checklist_support_required: str = Form(...),
    checklist_collections: str = Form(...),
    checklist_next_order: str = Form(...),
    owner_feedback: str = Form(default=""),
    sales_barriers: str = Form(default=""),
    agreed_action: str = Form(default=""),
    follow_up_date: str = Form(default=""),
    collection_amount: str = Form(default=""),
    proposed_order: str = Form(default=""),
    connection: sqlite3.Connection = Depends(get_connection),
) -> RedirectResponse:
    _selected_bdm(connection, bdm_code)
    visit = connection.execute(
        """
        SELECT fv.*, o.outlet_type FROM field_visits fv
        JOIN outlets o ON o.outlet_code = fv.outlet_code
        WHERE fv.visit_id = ?
        """,
        (visit_id,),
    ).fetchone()
    if visit is None:
        raise HTTPException(status_code=404, detail="Visit not found")
    if visit["bdm_code"] != bdm_code:
        raise HTTPException(status_code=403, detail="Visit belongs to another BDM")
    _require_assigned_outlet(connection, visit["outlet_code"], bdm_code)
    if visit["checked_out_at"] is not None:
        return _redirect_with_bdm(f"/visits/{visit_id}/outcome", bdm_code)

    checklist = checklist_for_type(visit["outlet_type"])
    submitted = {
        "sales_performance": checklist_sales_performance,
        "business_barriers": checklist_business_barriers,
        "support_required": checklist_support_required,
        "collections": checklist_collections,
        "next_order": checklist_next_order,
    }
    if any(value not in CHECKLIST_RESPONSES for value in submitted.values()):
        raise HTTPException(status_code=400, detail="Choose a response for every checklist item")
    checklist_data = [
        {**item, "response": submitted[item["key"]]}
        for item in checklist
    ]
    action = agreed_action.strip()
    due_date = follow_up_date.strip()
    if bool(action) != bool(due_date):
        raise HTTPException(
            status_code=400,
            detail="Provide both an agreed action and a follow-up date, or leave both blank",
        )
    if due_date:
        try:
            date.fromisoformat(due_date)
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Follow-up date must be YYYY-MM-DD") from error
    amount = _optional_float(collection_amount, "Collection amount")
    if amount is not None and amount < 0:
        raise HTTPException(status_code=400, detail="Collection amount cannot be negative")
    owner_notes = _bounded_text(owner_feedback, "Owner feedback", 2000)
    barrier_notes = _bounded_text(sales_barriers, "Sales barriers", 2000)
    action = _bounded_text(action, "Agreed action", 1000)
    order_notes = _bounded_text(proposed_order, "Proposed order", 1000)

    checked_out = _iso_timestamp(_server_timestamp())
    duration = _duration_minutes(visit["checked_in_at"], checked_out)
    with connection:
        update = connection.execute(
            """
            UPDATE field_visits
            SET checked_out_at = ?, duration_mins = ?, checklist_responses = ?,
                owner_feedback = ?, sales_barriers = ?, agreed_action = ?,
                collection_amount = ?, proposed_order = ?
            WHERE visit_id = ? AND checked_out_at IS NULL
            """,
            (
                checked_out,
                duration,
                json.dumps(checklist_data, ensure_ascii=False),
                owner_notes,
                barrier_notes,
                action,
                amount,
                order_notes,
                visit_id,
            ),
        )
        if update.rowcount == 1 and action and due_date:
            connection.execute(
                """
                INSERT INTO follow_ups (
                    outlet_code, bdm_code, field_visit_id, agreed_action, due_date, status
                ) VALUES (?, ?, ?, ?, ?, 'pending')
                """,
                (visit["outlet_code"], bdm_code, visit_id, action, due_date),
            )
    return _redirect_with_bdm(f"/visits/{visit_id}/outcome", bdm_code)


@app.get("/follow-ups", response_class=HTMLResponse)
def follow_ups_page(
    request: Request,
    bdm_code: str | None = None,
    connection: sqlite3.Connection = Depends(get_connection),
) -> HTMLResponse:
    selected = _selected_bdm(connection, bdm_code)
    rows = connection.execute(
        """
        SELECT f.follow_up_id, f.outlet_code, f.agreed_action, f.due_date,
               f.status, f.created_at, o.outlet_name
        FROM follow_ups f JOIN outlets o ON o.outlet_code = f.outlet_code
        WHERE f.bdm_code = ?
        ORDER BY CASE WHEN lower(COALESCE(f.status, 'pending')) = 'completed'
                      THEN 1 ELSE 0 END,
                 f.due_date IS NULL, f.due_date, f.follow_up_id
        """,
        (selected["bdm_code"],),
    ).fetchall()
    pending = [row for row in rows if (row["status"] or "pending").lower() != "completed"]
    completed = [row for row in rows if (row["status"] or "").lower() == "completed"]
    return _render(
        request,
        "follow_ups.html",
        "Follow-ups",
        connection,
        selected["bdm_code"],
        pending_follow_ups=rows_as_dicts(pending),
        completed_follow_ups=rows_as_dicts(completed),
    )


@app.post("/follow-ups/{follow_up_id}/complete")
def complete_follow_up(
    follow_up_id: int,
    bdm_code: str = Form(...),
    connection: sqlite3.Connection = Depends(get_connection),
) -> RedirectResponse:
    _selected_bdm(connection, bdm_code)
    follow_up = connection.execute(
        "SELECT bdm_code FROM follow_ups WHERE follow_up_id = ?",
        (follow_up_id,),
    ).fetchone()
    if follow_up is None:
        raise HTTPException(status_code=404, detail="Follow-up not found")
    if follow_up["bdm_code"] != bdm_code:
        raise HTTPException(status_code=403, detail="Follow-up belongs to another BDM")
    with connection:
        connection.execute(
            "UPDATE follow_ups SET status = 'completed' WHERE follow_up_id = ? AND bdm_code = ?",
            (follow_up_id, bdm_code),
        )
    return _redirect_with_bdm("/follow-ups", bdm_code)


def _management_filters(
    bdm_code: str | None,
    territory: str | None,
) -> tuple[str, list[str]]:
    conditions = ["1 = 1"]
    parameters: list[str] = []
    if bdm_code:
        conditions.append("o.bdm_code = ?")
        parameters.append(bdm_code)
    if territory == "Unassigned":
        conditions.append("o.bdm_code IS NULL")
    elif territory:
        conditions.append("b.territory = ?")
        parameters.append(territory)
    return " AND ".join(conditions), parameters


@app.get("/management", response_class=HTMLResponse)
def management_dashboard(
    request: Request,
    bdm_code: str | None = None,
    territory: str | None = None,
    connection: sqlite3.Connection = Depends(get_connection),
) -> HTMLResponse:
    if bdm_code:
        _selected_bdm(connection, bdm_code)
    territory_rows = connection.execute(
        """
        SELECT territory FROM bdms
        UNION SELECT 'Unassigned'
        WHERE EXISTS (SELECT 1 FROM outlets WHERE bdm_code IS NULL)
        ORDER BY territory
        """
    ).fetchall()
    territories = [row["territory"] for row in territory_rows]
    if territory and territory not in territories:
        raise HTTPException(status_code=404, detail="Territory not found")

    filter_sql, filter_values = _management_filters(bdm_code, territory)
    total_outlets = connection.execute(
        "SELECT count(*) FROM outlets"
    ).fetchone()[0]
    total_bdms = connection.execute(
        "SELECT count(*) FROM bdms"
    ).fetchone()[0]
    scoped_outlets = connection.execute(
        f"""
        SELECT count(*) FROM outlets o
        LEFT JOIN bdms b ON b.bdm_code = o.bdm_code
        WHERE {filter_sql}
        """,
        filter_values,
    ).fetchone()[0]

    latest_month = connection.execute(
        "SELECT MAX(month) AS latest_month FROM monthly_billing"
    ).fetchone()["latest_month"]
    latest_billed_outlets = 0
    latest_billing_rows = 0
    if latest_month:
        latest_counts = connection.execute(
            f"""
            SELECT count(DISTINCT mb.outlet_code) AS outlets,
                   count(*) AS rows
            FROM monthly_billing mb
            JOIN outlets o ON o.outlet_code = mb.outlet_code
            LEFT JOIN bdms b ON b.bdm_code = o.bdm_code
            WHERE mb.month = ? AND {filter_sql}
            """,
            [latest_month, *filter_values],
        ).fetchone()
        latest_billed_outlets = latest_counts["outlets"]
        latest_billing_rows = latest_counts["rows"]
    no_latest_billing = max(0, scoped_outlets - latest_billed_outlets)

    trend_rows = connection.execute(
        f"""
        SELECT mb.month, count(*) AS row_count, count(mb.value) AS value_count,
               sum(mb.value) AS recorded_value
        FROM monthly_billing mb
        JOIN outlets o ON o.outlet_code = mb.outlet_code
        LEFT JOIN bdms b ON b.bdm_code = o.bdm_code
        WHERE {filter_sql}
        GROUP BY mb.month
        """,
        filter_values,
    ).fetchall()
    trend_by_month = {row["month"]: row for row in trend_rows}
    trend_months = (
        [month_shift(latest_month, offset) for offset in range(-5, 1)]
        if latest_month
        else []
    )
    billing_trend = [
        {
            "month": month,
            "value": (
                trend_by_month[month]["recorded_value"]
                if month in trend_by_month and trend_by_month[month]["value_count"]
                else None
            ),
            "record_count": trend_by_month[month]["row_count"] if month in trend_by_month else 0,
        }
        for month in trend_months
    ]

    coverage = connection.execute(
        f"""
        SELECT COALESCE(b.territory, 'Unassigned') AS territory,
               count(DISTINCT o.outlet_code) AS outlet_count,
               count(DISTINCT hv.outlet_code) AS outlets_with_historical_visits,
               max(hv.visit_date) AS latest_historical_visit
        FROM outlets o
        LEFT JOIN bdms b ON b.bdm_code = o.bdm_code
        LEFT JOIN historical_visits hv ON hv.outlet_code = o.outlet_code
        WHERE {filter_sql}
        GROUP BY COALESCE(b.territory, 'Unassigned')
        ORDER BY territory
        """,
        filter_values,
    ).fetchall()
    territory_coverage = [
        {
            **dict(row),
            "coverage_percent": (
                row["outlets_with_historical_visits"] / row["outlet_count"] * 100
                if row["outlet_count"]
                else None
            ),
        }
        for row in coverage
    ]

    field_visit_totals = connection.execute(
        f"""
        SELECT count(*) AS visits, count(collection_amount) AS known_collections,
               sum(collection_amount) AS collection_total
        FROM field_visits fv
        JOIN outlets o ON o.outlet_code = fv.outlet_code
        LEFT JOIN bdms b ON b.bdm_code = o.bdm_code
        WHERE {filter_sql}
        """,
        filter_values,
    ).fetchone()
    field_visits = connection.execute(
        f"""
        SELECT fv.visit_id, fv.checked_in_at, fv.checked_out_at, fv.identification_method,
               fv.verification_status, fv.distance_from_outlet_m,
               fv.verification_exception_reason, fv.collection_amount, fv.proposed_order,
               o.outlet_code, o.outlet_name, b.name AS bdm_name, b.territory
        FROM field_visits fv
        JOIN outlets o ON o.outlet_code = fv.outlet_code
        LEFT JOIN bdms b ON b.bdm_code = fv.bdm_code
        WHERE {filter_sql}
        ORDER BY fv.checked_in_at DESC LIMIT 100
        """,
        filter_values,
    ).fetchall()
    pending_follow_ups = connection.execute(
        f"""
        SELECT f.follow_up_id, f.agreed_action, f.due_date, f.status,
               o.outlet_code, o.outlet_name, b.name AS bdm_name, b.territory
        FROM follow_ups f
        JOIN outlets o ON o.outlet_code = f.outlet_code
        LEFT JOIN bdms b ON b.bdm_code = f.bdm_code
        WHERE lower(COALESCE(f.status, 'pending')) <> 'completed'
          AND {filter_sql}
        ORDER BY f.due_date IS NULL, f.due_date LIMIT 100
        """,
        filter_values,
    ).fetchall()

    historical_period = connection.execute(
        """
        SELECT max(visit_date) AS latest_visit FROM historical_visits
        """
    ).fetchone()["latest_visit"]
    return _render(
        request,
        "management.html",
        "Management Dashboard",
        connection,
        bdm_code,
        total_outlets=total_outlets,
        total_bdms=total_bdms,
        scoped_outlets=scoped_outlets,
        latest_month=latest_month,
        latest_billed_outlets=latest_billed_outlets,
        latest_billing_rows=latest_billing_rows,
        no_latest_billing=no_latest_billing,
        billing_trend=billing_trend,
        territory_coverage=territory_coverage,
        field_visit_count=field_visit_totals["visits"],
        known_collections=field_visit_totals["known_collections"],
        collection_total=field_visit_totals["collection_total"],
        field_visits=rows_as_dicts(field_visits),
        pending_follow_ups=rows_as_dicts(pending_follow_ups),
        territories=territories,
        territory_filter=territory or "",
        historical_period=historical_period,
    )
