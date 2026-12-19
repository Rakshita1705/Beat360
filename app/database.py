"""SQLite connection and schema management."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_PATH = Path(
    os.environ.get("BEAT360_DATABASE_PATH", str(ROOT / "data" / "beat360.sqlite"))
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS bdms (
    bdm_code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    territory TEXT NOT NULL,
    territory_original TEXT NOT NULL,
    phone TEXT,
    joined_date TEXT,
    joined_date_original TEXT
);

CREATE TABLE IF NOT EXISTS outlets (
    outlet_code TEXT PRIMARY KEY,
    outlet_name TEXT,
    outlet_type TEXT NOT NULL,
    town TEXT NOT NULL,
    town_original TEXT NOT NULL,
    owner_name TEXT,
    phone TEXT,
    onboarded_date TEXT,
    onboarded_date_original TEXT,
    credit_days INTEGER,
    credit_terms TEXT,
    credit_terms_original TEXT,
    latitude REAL,
    longitude REAL,
    status TEXT,
    status_original TEXT,
    bdm_code TEXT,
    FOREIGN KEY (bdm_code) REFERENCES bdms (bdm_code)
);

CREATE TABLE IF NOT EXISTS monthly_billing (
    outlet_code TEXT NOT NULL,
    month TEXT NOT NULL,
    units INTEGER NOT NULL,
    value REAL,
    PRIMARY KEY (outlet_code, month),
    FOREIGN KEY (outlet_code) REFERENCES outlets (outlet_code)
);

CREATE TABLE IF NOT EXISTS historical_visits (
    visit_id TEXT PRIMARY KEY,
    bdm_code TEXT NOT NULL,
    outlet_code TEXT NOT NULL,
    bdm_name_original TEXT NOT NULL,
    outlet_name_original TEXT,
    visit_date TEXT NOT NULL,
    visit_date_original TEXT NOT NULL,
    check_in_time TEXT,
    duration_mins REAL,
    purpose TEXT,
    purpose_original TEXT,
    remarks TEXT,
    FOREIGN KEY (bdm_code) REFERENCES bdms (bdm_code),
    FOREIGN KEY (outlet_code) REFERENCES outlets (outlet_code)
);

CREATE TABLE IF NOT EXISTS field_visits (
    visit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    outlet_code TEXT NOT NULL,
    bdm_code TEXT NOT NULL,
    checked_in_at TEXT NOT NULL,
    checked_out_at TEXT,
    latitude REAL,
    longitude REAL,
    location_accuracy_m REAL,
    verification_status TEXT,
    identification_method TEXT,
    verification_exception_reason TEXT,
    distance_from_outlet_m REAL,
    checklist_responses TEXT,
    owner_feedback TEXT,
    sales_barriers TEXT,
    agreed_action TEXT,
    collection_amount REAL,
    proposed_order TEXT,
    duration_mins REAL,
    submission_token TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (outlet_code) REFERENCES outlets (outlet_code),
    FOREIGN KEY (bdm_code) REFERENCES bdms (bdm_code)
);

CREATE TABLE IF NOT EXISTS follow_ups (
    follow_up_id INTEGER PRIMARY KEY AUTOINCREMENT,
    outlet_code TEXT NOT NULL,
    bdm_code TEXT NOT NULL,
    historical_visit_id TEXT,
    field_visit_id INTEGER,
    agreed_action TEXT NOT NULL,
    due_date TEXT,
    status TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (historical_visit_id IS NULL OR field_visit_id IS NULL),
    FOREIGN KEY (outlet_code) REFERENCES outlets (outlet_code),
    FOREIGN KEY (bdm_code) REFERENCES bdms (bdm_code),
    FOREIGN KEY (historical_visit_id) REFERENCES historical_visits (visit_id),
    FOREIGN KEY (field_visit_id) REFERENCES field_visits (visit_id)
);

CREATE INDEX IF NOT EXISTS idx_outlets_bdm_code ON outlets (bdm_code);
CREATE INDEX IF NOT EXISTS idx_monthly_billing_outlet_month
    ON monthly_billing (outlet_code, month);
CREATE INDEX IF NOT EXISTS idx_historical_visits_outlet_date
    ON historical_visits (outlet_code, visit_date);
CREATE INDEX IF NOT EXISTS idx_field_visits_outlet_checkin
    ON field_visits (outlet_code, checked_in_at);
CREATE INDEX IF NOT EXISTS idx_follow_ups_bdm_status
    ON follow_ups (bdm_code, status);
"""


def connect_database(
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> sqlite3.Connection:
    """Open a row-addressable SQLite connection with FK enforcement enabled."""
    path = Path(database_path)
    if str(database_path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(database_path), check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(
    database_path: str | Path = DEFAULT_DATABASE_PATH,
) -> None:
    """Create the application tables and indexes if they do not exist."""
    connection = connect_database(database_path)
    try:
        connection.executescript(SCHEMA)
        existing_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(field_visits)")
        }
        additive_columns = {
            "identification_method": "TEXT",
            "verification_exception_reason": "TEXT",
            "distance_from_outlet_m": "REAL",
            "sales_barriers": "TEXT",
            "agreed_action": "TEXT",
            "duration_mins": "REAL",
            "submission_token": "TEXT",
        }
        for column_name, column_type in additive_columns.items():
            if column_name not in existing_columns:
                connection.execute(
                    f"ALTER TABLE field_visits ADD COLUMN {column_name} {column_type}"
                )
        index = connection.execute(
            """
            SELECT sql FROM sqlite_master
            WHERE type = 'index' AND name = 'idx_field_visits_submission_token'
            """
        ).fetchone()
        if index is not None and "WHERE" in (index["sql"] or "").upper():
            connection.execute("DROP INDEX idx_field_visits_submission_token")
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_field_visits_submission_token
            ON field_visits (submission_token)
            """
        )
        connection.commit()
    finally:
        connection.close()
