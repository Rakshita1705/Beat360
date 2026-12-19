from pathlib import Path

import pytest

from app.database import connect_database, initialize_database
from scripts.import_data import (
    import_data,
    normalize_credit_terms,
    normalize_purpose,
    normalize_status,
    normalize_town,
    parse_date,
    read_csv,
    verify_source_counts,
)


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Madras", "Chennai"),
        ("Mdu", "Madurai"),
        ("CBE", "Coimbatore"),
        ("Tanjore", "Thanjavur"),
        ("Nellai", "Tirunelveli"),
        ("Tiruchirappalli", "Trichy"),
        ("Tiruppur", "Tiruppur"),
    ],
)
def test_town_normalization(value, expected):
    assert normalize_town(value) == expected


def test_date_format_normalization():
    assert parse_date("05/05/2026", field_name="Visit Date") == "2026-05-05"
    assert parse_date("2026-07-04", field_name="Visit Date") == "2026-07-04"
    assert parse_date("2026-07", field_name="Month") == "2026-07"
    assert parse_date("01-Apr-21", field_name="Onboarded") == "2021-04-01"
    with pytest.raises(ValueError, match="Unrecognized"):
        parse_date("not-a-date", field_name="Visit Date")


def test_credit_terms_and_categories_are_normalized_without_fabrication():
    assert normalize_credit_terms("0") == (0, "0 days")
    assert normalize_credit_terms("30 days") == (30, "30 days")
    assert normalize_credit_terms("COD") == (None, "COD")
    assert normalize_credit_terms("") == (None, None)
    assert normalize_status("ACTIVE") == "Active"
    assert normalize_status("Hold") == "Hold"
    assert normalize_status("") is None
    assert normalize_purpose("routine") == "Routine visit"
    assert normalize_purpose("followup") == "Follow up"
    assert normalize_purpose("") is None


def test_source_count_discrepancies_are_explicit():
    with pytest.raises(ValueError, match="Source record count discrepancy"):
        verify_source_counts(
            {
                "bdms.csv": [None] * 12,
                "outlets.csv": [None] * 819,
                "billing-monthly.csv": [None] * 2142,
                "visit-log.csv": [None] * 5904,
            }
        )


def test_source_headers_are_normalized_to_snake_case():
    frame = read_csv(RAW_DIR, "visit-log.csv")
    assert "duration_mins" in frame.columns
    assert "visit_date" in frame.columns
    assert frame["bdm_code"].map(type).eq(str).all()


def test_import_counts_mapping_and_repeat_run_safety(tmp_path):
    database_path = tmp_path / "phase2.sqlite"
    expected = {
        "bdms": 12,
        "outlets": 820,
        "monthly_billing": 2142,
        "historical_visits": 5904,
    }

    assert import_data(RAW_DIR, database_path) == expected

    connection = connect_database(database_path)
    try:
        unmatched = connection.execute(
            "SELECT count(*) FROM outlets WHERE town = 'Tiruppur' AND bdm_code IS NULL"
        ).fetchone()[0]
        assert unmatched == 22
        assert connection.execute(
            "SELECT bdm_code FROM outlets WHERE outlet_code = 'OA0003'"
        ).fetchone()[0] == "BDM001"
        assert connection.execute(
            "SELECT count(*) FROM outlets WHERE latitude IS NULL AND longitude IS NULL"
        ).fetchone()[0] == 108
        assert connection.execute(
            "SELECT credit_days FROM outlets WHERE outlet_code = 'OA0002'"
        ).fetchone()[0] is None
        assert connection.execute(
            "SELECT phone FROM bdms WHERE bdm_code = 'BDM003'"
        ).fetchone()[0] == "62215-26210"

        connection.execute(
            """
            INSERT INTO field_visits (outlet_code, bdm_code, checked_in_at)
            VALUES (?, ?, ?)
            """,
            ("OA0001", "BDM001", "2026-12-19T10:00:00"),
        )
        field_visit_id = connection.execute(
            "SELECT visit_id FROM field_visits"
        ).fetchone()[0]
        connection.execute(
            """
            INSERT INTO follow_ups (outlet_code, bdm_code, field_visit_id, agreed_action)
            VALUES (?, ?, ?, ?)
            """,
            ("OA0001", "BDM001", field_visit_id, "Confirm next order"),
        )
        connection.commit()
    finally:
        connection.close()

    assert import_data(RAW_DIR, database_path) == expected
    connection = connect_database(database_path)
    try:
        counts = {
            table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in (
                "bdms", "outlets", "monthly_billing", "historical_visits",
                "field_visits", "follow_ups",
            )
        }
        assert counts == {
            "bdms": 12,
            "outlets": 820,
            "monthly_billing": 2142,
            "historical_visits": 5904,
            "field_visits": 1,
            "follow_ups": 1,
        }
    finally:
        connection.close()


def test_database_enables_foreign_keys_and_has_six_tables(tmp_path):
    database_path = tmp_path / "schema.sqlite"
    initialize_database(database_path)
    connection = connect_database(database_path)
    try:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        assert {
            "bdms", "outlets", "monthly_billing", "historical_visits",
            "field_visits", "follow_ups",
        } <= tables
    finally:
        connection.close()
