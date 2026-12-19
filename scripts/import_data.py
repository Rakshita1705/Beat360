"""Clean the original CSVs and import their records into SQLite."""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import re
import sqlite3
import sys
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.database import DEFAULT_DATABASE_PATH, connect_database, initialize_database


DEFAULT_RAW_DIR = ROOT / "data" / "raw"
EXPECTED_ROWS = {
    "bdms.csv": 12,
    "outlets.csv": 820,
    "billing-monthly.csv": 2142,
    "visit-log.csv": 5904,
}
TOWN_ALIASES = {
    "madras": "Chennai",
    "mdu": "Madurai",
    "cbe": "Coimbatore",
    "tanjore": "Thanjavur",
    "nellai": "Tirunelveli",
    "tiruchirappalli": "Trichy",
    "trichy": "Trichy",
}
PURPOSE_ALIASES = {
    "routine": "Routine visit",
    "routine visit": "Routine visit",
    "new onboarding": "New onboarding",
    "followup": "Follow up",
    "follow up": "Follow up",
    "collection": "Collection",
    "order": "Order",
    "complaint": "Complaint",
    "stock check": "Stock check",
}
STATUS_ALIASES = {
    "active": "Active",
    "dormant": "Dormant",
    "hold": "Hold",
    "inactive": "Inactive",
}
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%b-%y", "%Y-%m")
REQUIRED_COLUMNS = {
    "bdms.csv": {"BDM Code", "Name", "Territory", "Phone", "Joined"},
    "outlets.csv": {
        "Outlet Code", "Outlet Name", "Type", "Town", "Owner Name", "Phone",
        "Onboarded", "Credit Days", "Latitude", "Longitude", "Status",
    },
    "billing-monthly.csv": {"Outlet Code", "Month", "Units", "Value"},
    "visit-log.csv": {
        "Visit ID", "BDM Code", "BDM Name", "Outlet Code", "Outlet Name",
        "Visit Date", "Check In", "Duration (mins)", "Purpose", "Remarks",
    },
}


def nullable_text(value: Any) -> str | None:
    """Return trimmed text or None without converting numeric-looking IDs."""
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text or None


def normalize_column_name(value: str) -> str:
    """Convert a CSV header to a stable snake_case identifier."""
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", value.strip().casefold())).strip("_")


def normalize_town(value: Any) -> str | None:
    text = nullable_text(value)
    if text is None:
        return None
    key = text.casefold()
    return TOWN_ALIASES.get(key, text.title())


def normalize_status(value: Any) -> str | None:
    text = nullable_text(value)
    if text is None:
        return None
    return STATUS_ALIASES.get(text.casefold(), text.title())


def normalize_purpose(value: Any) -> str | None:
    text = nullable_text(value)
    if text is None:
        return None
    return PURPOSE_ALIASES.get(text.casefold(), text.title())


def parse_date(value: Any, *, field_name: str) -> str | None:
    text = nullable_text(value)
    if text is None:
        return None
    for date_format in DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, date_format)
            return parsed.strftime("%Y-%m") if date_format == "%Y-%m" else parsed.date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized {field_name} date: {text!r}")


def normalize_credit_terms(value: Any) -> tuple[int | None, str | None]:
    """Return numeric days where explicit, plus a normalized descriptive term."""
    text = nullable_text(value)
    if text is None:
        return None, None
    if text.casefold() == "cod":
        return None, "COD"
    match = re.fullmatch(r"(\d+)(?:\s*days?)?", text, flags=re.IGNORECASE)
    if match:
        days = int(match.group(1))
        return days, f"{days} days"
    return None, text


def parse_optional_float(value: Any, *, field_name: str, source_row: int) -> float | None:
    text = nullable_text(value)
    if text is None:
        return None
    try:
        return float(text)
    except ValueError as error:
        raise ValueError(f"Invalid {field_name} at CSV row {source_row}: {text!r}") from error


def parse_optional_int(value: Any, *, field_name: str, source_row: int) -> int | None:
    text = nullable_text(value)
    if text is None:
        return None
    try:
        number = float(text)
    except ValueError as error:
        raise ValueError(f"Invalid {field_name} at CSV row {source_row}: {text!r}") from error
    if not number.is_integer():
        raise ValueError(f"Non-integral {field_name} at CSV row {source_row}: {text!r}")
    return int(number)


def read_csv(raw_dir: Path, filename: str) -> pd.DataFrame:
    path = raw_dir / filename
    if not path.is_file():
        raise FileNotFoundError(f"Required source CSV is missing: {path}")
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    original_columns = list(frame.columns)
    normalized_columns = [normalize_column_name(str(column)) for column in original_columns]
    required_columns = {
        normalize_column_name(column) for column in REQUIRED_COLUMNS[filename]
    }
    missing_columns = required_columns - set(normalized_columns)
    if missing_columns:
        raise ValueError(f"{filename} is missing required columns: {', '.join(sorted(missing_columns))}")
    if len(normalized_columns) != len(set(normalized_columns)):
        raise ValueError(f"{filename} has column names that collide after normalization")
    frame.columns = normalized_columns
    return frame


def verify_source_counts(frames: dict[str, pd.DataFrame]) -> None:
    discrepancies = [
        f"{filename}: expected {expected}, found {len(frames[filename])}"
        for filename, expected in EXPECTED_ROWS.items()
        if len(frames[filename]) != expected
    ]
    if discrepancies:
        raise ValueError("Source record count discrepancy: " + "; ".join(discrepancies))


def _insert_bdms(connection: sqlite3.Connection, frame: pd.DataFrame) -> None:
    rows = []
    for index, row in frame.iterrows():
        source_row = index + 2
        code = nullable_text(row["bdm_code"])
        name = nullable_text(row["name"])
        territory = normalize_town(row["territory"])
        if not code or not name or not territory:
            raise ValueError(f"Missing required BDM code/name/territory at bdms.csv row {source_row}")
        rows.append(
            (
                code, name, territory, nullable_text(row["territory"]),
                nullable_text(row["phone"]),
                parse_date(row["joined"], field_name=f"Joined at bdms.csv row {source_row}"),
                nullable_text(row["joined"]),
            )
        )
    connection.executemany(
        """
        INSERT INTO bdms
            (bdm_code, name, territory, territory_original, phone, joined_date,
             joined_date_original)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (bdm_code) DO UPDATE SET
            name = excluded.name,
            territory = excluded.territory,
            territory_original = excluded.territory_original,
            phone = excluded.phone,
            joined_date = excluded.joined_date,
            joined_date_original = excluded.joined_date_original
        """,
        rows,
    )


def _bdm_codes_by_territory(connection: sqlite3.Connection) -> dict[str, str]:
    # A territory with multiple BDMs cannot be assigned uniquely; leave it unassigned.
    grouped: dict[str, list[str]] = {}
    for row in connection.execute("SELECT bdm_code, territory FROM bdms"):
        grouped.setdefault(row["territory"].casefold(), []).append(row["bdm_code"])
    return {
        territory: codes[0]
        for territory, codes in grouped.items()
        if len(codes) == 1
    }


def _insert_outlets(connection: sqlite3.Connection, frame: pd.DataFrame) -> None:
    bdm_by_territory = _bdm_codes_by_territory(connection)
    rows = []
    for index, row in frame.iterrows():
        source_row = index + 2
        code = nullable_text(row["outlet_code"])
        town_original = nullable_text(row["town"])
        town = normalize_town(town_original)
        outlet_type = nullable_text(row["type"])
        if not code or not town or not outlet_type:
            raise ValueError(f"Missing required outlet code/type/town at outlets.csv row {source_row}")
        credit_days, credit_terms = normalize_credit_terms(row["credit_days"])
        rows.append(
            (
                code,
                nullable_text(row["outlet_name"]),
                outlet_type,
                town,
                town_original,
                nullable_text(row["owner_name"]),
                nullable_text(row["phone"]),
                parse_date(row["onboarded"], field_name=f"Onboarded at outlets.csv row {source_row}"),
                nullable_text(row["onboarded"]),
                credit_days,
                credit_terms,
                nullable_text(row["credit_days"]),
                parse_optional_float(row["latitude"], field_name="latitude", source_row=source_row),
                parse_optional_float(row["longitude"], field_name="longitude", source_row=source_row),
                normalize_status(row["status"]),
                nullable_text(row["status"]),
                bdm_by_territory.get((town or "").casefold()),
            )
        )
    connection.executemany(
        """
        INSERT INTO outlets (
            outlet_code, outlet_name, outlet_type, town, town_original, owner_name,
            phone, onboarded_date, onboarded_date_original, credit_days, credit_terms, credit_terms_original,
            latitude, longitude, status, status_original, bdm_code
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (outlet_code) DO UPDATE SET
            outlet_name = excluded.outlet_name,
            outlet_type = excluded.outlet_type,
            town = excluded.town,
            town_original = excluded.town_original,
            owner_name = excluded.owner_name,
            phone = excluded.phone,
            onboarded_date = excluded.onboarded_date,
            onboarded_date_original = excluded.onboarded_date_original,
            credit_days = excluded.credit_days,
            credit_terms = excluded.credit_terms,
            credit_terms_original = excluded.credit_terms_original,
            latitude = excluded.latitude,
            longitude = excluded.longitude,
            status = excluded.status,
            status_original = excluded.status_original,
            bdm_code = excluded.bdm_code
        """,
        rows,
    )


def _insert_billing(connection: sqlite3.Connection, frame: pd.DataFrame) -> None:
    rows = []
    for index, row in frame.iterrows():
        source_row = index + 2
        outlet_code = nullable_text(row["outlet_code"])
        month = parse_date(row["month"], field_name=f"Month at billing-monthly.csv row {source_row}")
        units = parse_optional_int(row["units"], field_name="Units", source_row=source_row)
        value = parse_optional_float(row["value"], field_name="Value", source_row=source_row)
        if not outlet_code or month is None or units is None:
            raise ValueError(f"Missing required billing field at billing-monthly.csv row {source_row}")
        rows.append((outlet_code, month, units, value))
    connection.executemany(
        """
        INSERT INTO monthly_billing (outlet_code, month, units, value)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (outlet_code, month) DO UPDATE SET
            units = excluded.units,
            value = excluded.value
        """,
        rows,
    )


def _insert_historical_visits(connection: sqlite3.Connection, frame: pd.DataFrame) -> None:
    rows = []
    for index, row in frame.iterrows():
        source_row = index + 2
        visit_id = nullable_text(row["visit_id"])
        bdm_code = nullable_text(row["bdm_code"])
        outlet_code = nullable_text(row["outlet_code"])
        visit_date = parse_date(
            row["visit_date"],
            field_name=f"Visit Date at visit-log.csv row {source_row}",
        )
        bdm_name = nullable_text(row["bdm_name"])
        if not all((visit_id, bdm_code, outlet_code, visit_date, bdm_name)):
            raise ValueError(f"Missing required historical visit field at visit-log.csv row {source_row}")
        duration = parse_optional_float(
            row["duration_mins"],
            field_name="Duration (mins)",
            source_row=source_row,
        )
        rows.append(
            (
                visit_id,
                bdm_code,
                outlet_code,
                bdm_name,
                nullable_text(row["outlet_name"]),
                visit_date,
                nullable_text(row["visit_date"]),
                nullable_text(row["check_in"]),
                duration,
                normalize_purpose(row["purpose"]),
                nullable_text(row["purpose"]),
                nullable_text(row["remarks"]),
            )
        )
    connection.executemany(
        """
        INSERT INTO historical_visits (
            visit_id, bdm_code, outlet_code, bdm_name_original, outlet_name_original,
            visit_date, visit_date_original, check_in_time, duration_mins, purpose,
            purpose_original, remarks
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (visit_id) DO UPDATE SET
            bdm_code = excluded.bdm_code,
            outlet_code = excluded.outlet_code,
            bdm_name_original = excluded.bdm_name_original,
            outlet_name_original = excluded.outlet_name_original,
            visit_date = excluded.visit_date,
            visit_date_original = excluded.visit_date_original,
            check_in_time = excluded.check_in_time,
            duration_mins = excluded.duration_mins,
            purpose = excluded.purpose,
            purpose_original = excluded.purpose_original,
            remarks = excluded.remarks
        """,
        rows,
    )


def import_data(
    raw_dir: str | Path = DEFAULT_RAW_DIR,
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> dict[str, int]:
    """Import all expected source records atomically, safely on repeated runs."""
    raw_dir = Path(raw_dir)
    frames = {filename: read_csv(raw_dir, filename) for filename in EXPECTED_ROWS}
    verify_source_counts(frames)
    initialize_database(database_path)
    connection = connect_database(database_path)
    try:
        with connection:
            _insert_bdms(connection, frames["bdms.csv"])
            _insert_outlets(connection, frames["outlets.csv"])
            _insert_billing(connection, frames["billing-monthly.csv"])
            _insert_historical_visits(connection, frames["visit-log.csv"])
            foreign_key_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
            if foreign_key_errors:
                details = "; ".join(str(tuple(row)) for row in foreign_key_errors[:10])
                raise ValueError(f"Foreign key validation failed: {details}")
        return {
            "bdms": len(frames["bdms.csv"]),
            "outlets": len(frames["outlets.csv"]),
            "monthly_billing": len(frames["billing-monthly.csv"]),
            "historical_visits": len(frames["visit-log.csv"]),
        }
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--database", type=Path, default=DEFAULT_DATABASE_PATH)
    arguments = parser.parse_args()
    counts = import_data(arguments.raw_dir, arguments.database)
    print("Imported source rows successfully:")
    for table, count in counts.items():
        print(f"  {table}: {count}")
    print(f"Database: {arguments.database}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Data import failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
