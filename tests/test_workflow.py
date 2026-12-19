import asyncio
from pathlib import Path

import httpx

import app.main as main_module
from app.database import connect_database
from app.workflow import (
    CHECKLIST_TEMPLATES,
    MAX_WEEKLY_RECOMMENDATIONS,
    build_recommendations,
    checklist_for_type,
    haversine_distance_m,
)
from app.main import _billing_context
from scripts.import_data import import_data


ROOT = Path(__file__).resolve().parents[1]


def test_recommendations_are_capped_and_use_latest_data_period(tmp_path):
    database_path = tmp_path / "recommendations.sqlite"
    import_data(ROOT / "data" / "raw", database_path)
    connection = connect_database(database_path)
    try:
        plan = build_recommendations(connection, "BDM001", limit=100)
        assert plan["latest_month"] == "2026-07"
        assert plan["reference_date"] == "2026-07-31"
        assert len(plan["outlets"]) <= MAX_WEEKLY_RECOMMENDATIONS
        assert all(item["reasons"] for item in plan["outlets"])
    finally:
        connection.close()


def test_checklists_are_assumed_and_limited_to_five_items():
    assert CHECKLIST_TEMPLATES
    for outlet_type in CHECKLIST_TEMPLATES:
        checklist = checklist_for_type(outlet_type)
        assert len(checklist) <= 5
        assert {item["key"] for item in checklist} == {
            "sales_performance",
            "business_barriers",
            "support_required",
            "collections",
            "next_order",
        }


def test_haversine_distance_uses_meters():
    assert haversine_distance_m(13.0, 80.0, 13.0, 80.0) == 0
    assert 100 < haversine_distance_m(13.0, 80.0, 13.001, 80.0) < 120


def test_billing_summary_does_not_treat_missing_or_zero_as_sales(tmp_path):
    database_path = tmp_path / "billing-summary.sqlite"
    import_data(ROOT / "data" / "raw", database_path)
    connection = connect_database(database_path)
    try:
        missing = _billing_context(connection, "OA0001")
        assert missing["latest_month"] == "2026-07"
        assert missing["latest_has_record"] is False
        assert missing["latest_value"] is None
        assert missing["percentage_change"] is None
        assert "No billing record" in missing["percentage_note"]

        connection.execute(
            """
            INSERT INTO monthly_billing (outlet_code, month, units, value)
            VALUES ('OA0003', '2026-06', 1, 0)
            ON CONFLICT (outlet_code, month) DO UPDATE SET value = 0
            """
        )
        connection.execute(
            """
            INSERT INTO monthly_billing (outlet_code, month, units, value)
            VALUES ('OA0003', '2026-07', 1, 125)
            ON CONFLICT (outlet_code, month) DO UPDATE SET value = 125
            """
        )
        connection.commit()
        zero_previous = _billing_context(connection, "OA0003")
        assert zero_previous["latest_value"] == 125
        assert zero_previous["previous_value"] == 0
        assert zero_previous["percentage_change"] is None
        assert "previous-month value is zero" in zero_previous["percentage_note"]
    finally:
        connection.close()


def test_visit_check_in_outcome_and_follow_up_persist(tmp_path, monkeypatch):
    database_path = tmp_path / "workflow.sqlite"
    import_data(ROOT / "data" / "raw", database_path)
    monkeypatch.setattr(main_module, "DEFAULT_DATABASE_PATH", database_path)

    async def exercise_workflow():
        transport = httpx.ASGITransport(app=main_module.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            outlet_page = await client.get(
                "/outlets/OA0003", params={"bdm_code": "BDM001"}
            )
            assert outlet_page.status_code == 200
            qr = await client.get("/outlets/OA0003/qr.svg")
            assert qr.status_code == 200
            assert qr.headers["content-type"].startswith("image/svg+xml")
            assert b"<svg" in qr.content

            outlet_connection = connect_database(database_path)
            try:
                coordinates = outlet_connection.execute(
                    "SELECT latitude, longitude FROM outlets WHERE outlet_code = 'OA0003'"
                ).fetchone()
            finally:
                outlet_connection.close()
            with_location = await client.post(
                "/visits/check-in",
                data={
                    "bdm_code": "BDM001",
                    "outlet_code": "OA0003",
                    "submission_token": "c" * 32,
                    "identification_method": "qr_scan",
                    "latitude": str(coordinates["latitude"]),
                    "longitude": str(coordinates["longitude"]),
                    "location_accuracy_m": "8",
                },
                follow_redirects=False,
            )
            assert with_location.status_code == 303
            located_visit_id = int(
                with_location.headers["location"].split("/visits/")[1].split("/")[0]
            )
            outlet_connection = connect_database(database_path)
            try:
                located_visit = outlet_connection.execute(
                    "SELECT verification_status, distance_from_outlet_m, identification_method "
                    "FROM field_visits WHERE visit_id = ?",
                    (located_visit_id,),
                ).fetchone()
                assert located_visit["verification_status"] == "within_threshold"
                assert located_visit["distance_from_outlet_m"] == 0
                assert located_visit["identification_method"] == "qr_scan"
            finally:
                outlet_connection.close()

            assigned_checkin = await client.post(
                "/visits/check-in",
                data={
                    "bdm_code": "BDM001",
                    "outlet_code": "OA0003",
                    "submission_token": "a" * 32,
                    "identification_method": "manual",
                    "exception_reason": "Location permission denied",
                },
                follow_redirects=False,
            )
            assert assigned_checkin.status_code == 303
            outcome_url = assigned_checkin.headers["location"]
            visit_page = await client.get(outcome_url)
            assert visit_page.status_code == 200
            assert "location_unavailable" in visit_page.text

            repeated_checkin = await client.post(
                "/visits/check-in",
                data={
                    "bdm_code": "BDM001",
                    "outlet_code": "OA0003",
                    "submission_token": "a" * 32,
                    "identification_method": "manual",
                },
                follow_redirects=False,
            )
            assert repeated_checkin.headers["location"] == outcome_url

            wrong_assignment = await client.post(
                "/visits/check-in",
                data={
                    "bdm_code": "BDM001",
                    "outlet_code": "OA0001",
                    "submission_token": "b" * 32,
                    "identification_method": "manual",
                },
            )
            assert wrong_assignment.status_code == 403

            visit_id = int(outcome_url.split("/visits/")[1].split("/")[0])
            completed = await client.post(
                f"/visits/{visit_id}/complete",
                data={
                    "bdm_code": "BDM001",
                    "checklist_sales_performance": "completed",
                    "checklist_business_barriers": "not_discussed",
                    "checklist_support_required": "not_applicable",
                    "checklist_collections": "not_discussed",
                    "checklist_next_order": "completed",
                    "owner_feedback": "Requested product training",
                    "sales_barriers": "Limited display space",
                    "agreed_action": "Share training schedule",
                    "follow_up_date": "2026-12-20",
                    "collection_amount": "0.00",
                    "proposed_order": "Review next week",
                },
                follow_redirects=False,
            )
            assert completed.status_code == 303
            saved_page = await client.get(completed.headers["location"])
            assert saved_page.status_code == 200
            assert "Visit saved." in saved_page.text
            assert "Share training schedule" in saved_page.text
            assert "0.00" in saved_page.text

            connection = connect_database(database_path)
            try:
                visit = connection.execute(
                    "SELECT * FROM field_visits WHERE visit_id = ?", (visit_id,)
                ).fetchone()
                assert visit["checked_in_at"] is not None
                assert visit["checked_out_at"] is not None
                assert visit["duration_mins"] >= 0
                assert visit["verification_status"] == "location_unavailable"
                assert visit["identification_method"] == "manual"
                assert visit["collection_amount"] == 0
                assert connection.execute(
                    "SELECT count(*) FROM field_visits"
                ).fetchone()[0] == 2
                follow_up_id = connection.execute(
                    "SELECT follow_up_id FROM follow_ups WHERE field_visit_id = ?",
                    (visit_id,),
                ).fetchone()[0]
            finally:
                connection.close()

            wrong_follow_up_owner = await client.post(
                f"/follow-ups/{follow_up_id}/complete",
                data={"bdm_code": "BDM002"},
            )
            assert wrong_follow_up_owner.status_code == 403
            follow_up_page = await client.get(
                "/follow-ups", params={"bdm_code": "BDM001"}
            )
            assert "Share training schedule" in follow_up_page.text
            marked_done = await client.post(
                f"/follow-ups/{follow_up_id}/complete",
                data={"bdm_code": "BDM001"},
                follow_redirects=False,
            )
            assert marked_done.status_code == 303
            completed_page = await client.get(marked_done.headers["location"])
            assert "Completed" in completed_page.text
            connection = connect_database(database_path)
            try:
                assert connection.execute(
                    "SELECT status FROM follow_ups WHERE follow_up_id = ?",
                    (follow_up_id,),
                ).fetchone()[0] == "completed"
            finally:
                connection.close()

    asyncio.run(exercise_workflow())
