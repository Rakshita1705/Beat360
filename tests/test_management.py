import asyncio
from pathlib import Path

import httpx

import app.main as main_module
from app.database import connect_database
from scripts.import_data import import_data


ROOT = Path(__file__).resolve().parents[1]


def _client_test_runner(app, exercise):
    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            await exercise(client)

    asyncio.run(run())


def test_management_period_coverage_and_filters(tmp_path, monkeypatch):
    database_path = tmp_path / "management.sqlite"
    import_data(ROOT / "data" / "raw", database_path)
    monkeypatch.setattr(main_module, "DEFAULT_DATABASE_PATH", database_path)

    async def exercise(client):
        response = await client.get("/management")
        assert response.status_code == 200
        assert "Total outlets" in response.text
        assert "Total BDMs" in response.text
        assert "2026-07" in response.text
        assert "No billing record" in response.text
        assert "Historical visits · unverified" in response.text
        assert "Six-month billing trend" in response.text
        assert "Territory-wise outlet coverage" in response.text

        filtered = await client.get(
            "/management",
            params={"bdm_code": "BDM001", "territory": "Chennai"},
        )
        assert filtered.status_code == 200
        assert "Filter by BDM" in filtered.text

    _client_test_runner(main_module.app, exercise)


def test_management_shows_saved_visit_and_follow_up(tmp_path, monkeypatch):
    database_path = tmp_path / "management-records.sqlite"
    import_data(ROOT / "data" / "raw", database_path)
    connection = connect_database(database_path)
    try:
        cursor = connection.execute(
            """
            INSERT INTO field_visits (
                outlet_code, bdm_code, checked_in_at, checked_out_at,
                verification_status, identification_method, distance_from_outlet_m,
                owner_feedback, sales_barriers, agreed_action, collection_amount,
                proposed_order, duration_mins
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "OA0003",
                "BDM001",
                "2026-12-19T10:00:00+00:00",
                "2026-12-19T10:20:00+00:00",
                "within_threshold",
                "qr_scan",
                24.0,
                "Requested training",
                "Limited shelf space",
                "Share training schedule",
                1250.0,
                "Review two-unit order",
                20.0,
            ),
        )
        visit_id = cursor.lastrowid
        connection.execute(
            """
            INSERT INTO follow_ups (
                outlet_code, bdm_code, field_visit_id, agreed_action, due_date, status
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                "OA0003",
                "BDM001",
                visit_id,
                "Share training schedule",
                "2026-12-22",
                "pending",
            ),
        )
        connection.commit()
    finally:
        connection.close()
    monkeypatch.setattr(main_module, "DEFAULT_DATABASE_PATH", database_path)

    async def exercise(client):
        response = await client.get(
            "/management", params={"bdm_code": "BDM001"}
        )
        assert response.status_code == 200
        assert "New field visits" in response.text
        assert "within_threshold" in response.text
        assert "qr_scan" in response.text
        assert "1,250.00" in response.text
        assert "Review two-unit order" in response.text
        assert "Share training schedule" in response.text

    _client_test_runner(main_module.app, exercise)


def test_startup_imports_empty_database_once_and_keeps_new_records(tmp_path, monkeypatch):
    database_path = tmp_path / "startup.sqlite"
    monkeypatch.setattr(main_module, "DEFAULT_DATABASE_PATH", database_path)

    async def startup_twice():
        async with main_module.app.router.lifespan_context(main_module.app):
            connection = connect_database(database_path)
            try:
                assert connection.execute("SELECT count(*) FROM outlets").fetchone()[0] == 820
                assert connection.execute(
                    "SELECT count(*) FROM historical_visits"
                ).fetchone()[0] == 5904
            finally:
                connection.close()

        connection = connect_database(database_path)
        try:
            cursor = connection.execute(
                """
                INSERT INTO field_visits (outlet_code, bdm_code, checked_in_at)
                VALUES ('OA0003', 'BDM001', '2026-12-19T10:00:00+00:00')
                """
            )
            connection.execute(
                """
                INSERT INTO follow_ups (
                    outlet_code, bdm_code, field_visit_id, agreed_action, status
                ) VALUES ('OA0003', 'BDM001', ?, 'Keep existing follow-up', 'pending')
                """,
                (cursor.lastrowid,),
            )
            connection.commit()
        finally:
            connection.close()

        async with main_module.app.router.lifespan_context(main_module.app):
            connection = connect_database(database_path)
            try:
                assert connection.execute("SELECT count(*) FROM outlets").fetchone()[0] == 820
                assert connection.execute("SELECT count(*) FROM field_visits").fetchone()[0] == 1
                assert connection.execute("SELECT count(*) FROM follow_ups").fetchone()[0] == 1
            finally:
                connection.close()

    asyncio.run(startup_twice())
