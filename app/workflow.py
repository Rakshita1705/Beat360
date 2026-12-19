"""Small, rule-based helpers for the BDM field workflow."""

from __future__ import annotations

import calendar
from datetime import date, datetime
import math
import os
import sqlite3
from typing import Any


try:
    PROXIMITY_THRESHOLD_METERS = float(
        os.environ.get("BEAT360_PROXIMITY_THRESHOLD_METERS", "100")
    )
except ValueError as error:
    raise RuntimeError("BEAT360_PROXIMITY_THRESHOLD_METERS must be a positive number") from error
if not math.isfinite(PROXIMITY_THRESHOLD_METERS) or PROXIMITY_THRESHOLD_METERS <= 0:
    raise RuntimeError("BEAT360_PROXIMITY_THRESHOLD_METERS must be a positive number")

RECENT_VISIT_DAYS = 30
RECENT_BILLING_MONTHS = 3
MAX_WEEKLY_RECOMMENDATIONS = 25
EARTH_RADIUS_METERS = 6_371_000.0

CHECKLIST_TEMPLATES: dict[str, list[dict[str, str]]] = {
    "General Trade": [
        {"key": "sales_performance", "label": "Review recent sales and fast-/slow-moving products."},
        {"key": "business_barriers", "label": "Ask about customer demand, competition, or operating barriers."},
        {"key": "support_required", "label": "Identify product, merchandising, or scheme support needed."},
        {"key": "collections", "label": "Discuss any collection concern raised by the outlet; do not assume a balance."},
        {"key": "next_order", "label": "Discuss the next order and likely timing."},
    ],
    "Mobile Specialist": [
        {"key": "sales_performance", "label": "Review model-wise sales movement and customer demand."},
        {"key": "business_barriers", "label": "Ask about competitor offers, stock gaps, or conversion barriers."},
        {"key": "support_required", "label": "Check product training, display, and demo support needs."},
        {"key": "collections", "label": "Discuss any collection concern raised by the outlet; do not assume a balance."},
        {"key": "next_order", "label": "Discuss the next model mix and proposed order timing."},
    ],
    "Premium Reseller": [
        {"key": "sales_performance", "label": "Review premium-product sales and customer enquiries."},
        {"key": "business_barriers", "label": "Ask about premium customer conversion or competitive barriers."},
        {"key": "support_required", "label": "Check experience-zone, demo, and specialist-training support."},
        {"key": "collections", "label": "Discuss any collection concern raised by the outlet; do not assume a balance."},
        {"key": "next_order", "label": "Discuss premium stock needs and the next order."},
    ],
    "Multi-Yard": [
        {"key": "sales_performance", "label": "Review sales performance across the outlet's locations."},
        {"key": "business_barriers", "label": "Ask about location-level demand, competition, or supply barriers."},
        {"key": "support_required", "label": "Identify support needed across teams, displays, or locations."},
        {"key": "collections", "label": "Discuss any collection concern raised by the outlet; do not assume a balance."},
        {"key": "next_order", "label": "Discuss consolidated stock requirements and the next order."},
    ],
}


def checklist_for_type(outlet_type: str) -> list[dict[str, str]]:
    """Return a copy of the assumed checklist template for an outlet type."""
    template = CHECKLIST_TEMPLATES.get(outlet_type, CHECKLIST_TEMPLATES["General Trade"])
    return [dict(item) for item in template[:5]]


def haversine_distance_m(
    latitude_a: float,
    longitude_a: float,
    latitude_b: float,
    longitude_b: float,
) -> float:
    """Calculate great-circle distance between two WGS84 coordinate pairs."""
    lat_a, lat_b = math.radians(latitude_a), math.radians(latitude_b)
    delta_lat = math.radians(latitude_b - latitude_a)
    delta_lon = math.radians(longitude_b - longitude_a)
    haversine = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * EARTH_RADIUS_METERS * math.asin(min(1.0, math.sqrt(haversine)))


def month_shift(month_value: str, offset: int) -> str:
    parsed = datetime.strptime(month_value, "%Y-%m")
    month_index = parsed.year * 12 + parsed.month - 1 + offset
    year, month = divmod(month_index, 12)
    return f"{year:04d}-{month + 1:02d}"


def _as_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _latest_visit_dates(connection: sqlite3.Connection) -> dict[str, date]:
    result: dict[str, date] = {}
    rows = connection.execute(
        "SELECT outlet_code, visit_date FROM historical_visits"
    ).fetchall()
    rows += connection.execute(
        """
        SELECT outlet_code, COALESCE(checked_out_at, checked_in_at) AS visit_date
        FROM field_visits
        """
    ).fetchall()
    for row in rows:
        visit_date = _as_date(row["visit_date"])
        if visit_date and (
            row["outlet_code"] not in result or visit_date > result[row["outlet_code"]]
        ):
            result[row["outlet_code"]] = visit_date
    return result


def _reference_date(latest_month: str | None, last_visits: dict[str, date]) -> date | None:
    dates = list(last_visits.values())
    if latest_month:
        month_start = datetime.strptime(latest_month, "%Y-%m").date()
        dates.append(
            month_start.replace(day=calendar.monthrange(month_start.year, month_start.month)[1])
        )
    return max(dates) if dates else None


def build_recommendations(
    connection: sqlite3.Connection,
    bdm_code: str,
    limit: int = MAX_WEEKLY_RECOMMENDATIONS,
) -> dict[str, Any]:
    """Rank assigned outlets using latest-period billing and visit coverage."""
    latest_row = connection.execute(
        "SELECT MAX(month) AS latest_month FROM monthly_billing"
    ).fetchone()
    latest_month = latest_row["latest_month"] if latest_row else None
    previous_month = month_shift(latest_month, -1) if latest_month else None
    monthly_rows = connection.execute(
        """
        SELECT mb.outlet_code, mb.month, mb.value
        FROM monthly_billing mb
        JOIN outlets o ON o.outlet_code = mb.outlet_code
        WHERE o.bdm_code = ?
        ORDER BY mb.month
        """,
        (bdm_code,),
    ).fetchall()
    values_by_outlet: dict[str, dict[str, float | None]] = {}
    for row in monthly_rows:
        values_by_outlet.setdefault(row["outlet_code"], {})[row["month"]] = row["value"]

    outlets = connection.execute(
        """
        SELECT outlet_code, outlet_name, outlet_type, town, status
        FROM outlets WHERE bdm_code = ? ORDER BY outlet_name, outlet_code
        """,
        (bdm_code,),
    ).fetchall()
    last_visits = _latest_visit_dates(connection)
    reference_date = _reference_date(latest_month, last_visits)
    first_recent_month = (
        month_shift(latest_month, -(RECENT_BILLING_MONTHS - 1))
        if latest_month
        else None
    )
    window_months = (
        [month_shift(latest_month, -offset) for offset in range(5, -1, -1)]
        if latest_month
        else []
    )
    recommendations: list[dict[str, Any]] = []
    for outlet in outlets:
        code = outlet["outlet_code"]
        billing = values_by_outlet.get(code, {})
        latest_value = billing.get(latest_month) if latest_month else None
        previous_value = billing.get(previous_month) if previous_month else None
        last_billing_month = max(billing) if billing else None
        reasons: list[str] = []
        latest_record_exists = latest_month in billing if latest_month else False
        if latest_month and not latest_record_exists:
            reasons.append(
                f"No billing record in latest data month ({latest_month}); this is not treated as zero sales."
            )
        elif latest_month and latest_value is None:
            reasons.append(f"Billing amount for {latest_month} is unknown.")
        if (
            latest_month
            and latest_record_exists
            and latest_value is not None
            and previous_value is not None
            and previous_value > 0
            and latest_value < previous_value
        ):
            decline = (previous_value - latest_value) / previous_value * 100
            reasons.append(f"Billing value declined {decline:.0f}% from {previous_month}.")
        no_recent_billing = (
            latest_month is not None
            and (last_billing_month is None or last_billing_month < (first_recent_month or ""))
        )
        if no_recent_billing:
            reasons.append(
                f"No billing record in the latest {RECENT_BILLING_MONTHS} dataset months."
            )

        last_visit = last_visits.get(code)
        visit_age = (
            (reference_date - last_visit).days
            if reference_date is not None and last_visit is not None
            else None
        )
        visit_needs_attention = visit_age is None or visit_age >= RECENT_VISIT_DAYS
        if visit_age is None:
            reasons.append("No recorded visit in the available visit history.")
        elif visit_age >= RECENT_VISIT_DAYS:
            reasons.append(
                f"Last recorded visit was {visit_age} days before the dataset reference date "
                f"({reference_date.isoformat() if reference_date else 'unknown'})."
            )
        if not reasons:
            continue

        six_month_values = [
            billing[month]
            for month in window_months
            if month in billing and billing[month] is not None
        ]
        known_six_month_value = sum(six_month_values) if six_month_values else None
        priority_count = sum(
            (
                int(not latest_record_exists),
                int(
                    latest_value is not None
                    and previous_value is not None
                    and previous_value > 0
                    and latest_value < previous_value
                ),
                int(no_recent_billing),
                int(visit_needs_attention),
            )
        )
        recommendations.append(
            {
                **dict(outlet),
                "reasons": reasons,
                "latest_month": latest_month,
                "latest_value": latest_value,
                "previous_month": previous_month,
                "previous_value": previous_value,
                "six_month_value": known_six_month_value,
                "last_billing_month": last_billing_month,
                "last_visit_date": last_visit.isoformat() if last_visit else None,
                "visit_age_days": visit_age,
                "_priority_count": priority_count,
            }
        )

    recommendations.sort(
        key=lambda item: (
            -item["_priority_count"],
            -(item["six_month_value"] if item["six_month_value"] is not None else -1),
            -(item["visit_age_days"] if item["visit_age_days"] is not None else 10**9),
            item["outlet_code"],
        )
    )
    capped_limit = max(0, min(int(limit), MAX_WEEKLY_RECOMMENDATIONS))
    for item in recommendations:
        item.pop("_priority_count", None)
    return {
        "latest_month": latest_month,
        "previous_month": previous_month,
        "reference_date": reference_date.isoformat() if reference_date else None,
        "outlets": recommendations[:capped_limit],
    }
