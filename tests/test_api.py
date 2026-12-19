import asyncio
from pathlib import Path

import httpx

import app.main as main_module
from scripts.import_data import import_data


ROOT = Path(__file__).resolve().parents[1]


def test_api_endpoints_and_bdm_outlet_filter(tmp_path, monkeypatch):
    database_path = tmp_path / "api.sqlite"
    import_data(ROOT / "data" / "raw", database_path)
    monkeypatch.setattr(main_module, "DEFAULT_DATABASE_PATH", database_path)

    async def exercise_endpoints():
        transport = httpx.ASGITransport(app=main_module.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            home = await client.get("/")
            assert home.status_code == 200
            assert "BDM workspace" in home.text
            assert (await client.get("/health")).json() == {"status": "ok"}
            assert (await client.get("/beat-plan", params={"bdm_code": "BDM001"})).status_code == 200
            outlets_page = await client.get(
                "/outlets", params={"bdm_code": "BDM001", "q": "Madras"}
            )
            assert outlets_page.status_code == 200
            assert "Assigned outlets" in outlets_page.text
            assert (
                await client.get("/follow-ups", params={"bdm_code": "BDM001"})
            ).status_code == 200
            assert (
                await client.get(
                    "/visits/new", params={"outlet_code": "OA0003", "identify": "qr_scan"}
                )
            ).status_code == 200

            bdms = await client.get("/api/bdms")
            assert bdms.status_code == 200
            assert len(bdms.json()) == 12

            outlets = await client.get("/api/outlets", params={"bdm_code": "BDM001"})
            assert outlets.status_code == 200
            assert outlets.json()
            assert all(outlet["bdm_code"] == "BDM001" for outlet in outlets.json())
            assert len((await client.get("/api/outlets")).json()) == 820

            outlet = await client.get("/api/outlets/OA0001")
            assert outlet.status_code == 200
            assert outlet.json()["town"] == "Thanjavur"

            billing = await client.get("/api/outlets/OA0001/billing")
            assert billing.status_code == 200
            assert len(billing.json()) == 2

            visits = await client.get("/api/outlets/OA0001/visits")
            assert visits.status_code == 200
            assert "historical_visits" in visits.json()
            assert visits.json()["field_visits"] == []

            assert (await client.get("/api/outlets/NOT-FOUND")).status_code == 404
            assert (await client.get("/api/outlets/NOT-FOUND/billing")).status_code == 404
            assert (await client.get("/api/outlets/NOT-FOUND/visits")).status_code == 404

    asyncio.run(exercise_endpoints())
