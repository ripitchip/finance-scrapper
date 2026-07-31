from pathlib import Path

import httpx
import pytest

from app.connectors.base import ScoreResult
from app.auth import permissions_for_groups, user_from_claims
from app.main import create_app


class StubConnector:
    source = "stub"

    async def fetch_scores(self, isin):
        return ScoreResult(
            source=self.source,
            fields={"morningstar_rating": "4"},
            source_url="https://example.test",
        )


@pytest.mark.anyio
async def test_dashboard_requires_authentication(tmp_path):
    app = create_app(data_dir=tmp_path, auth_required=True)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/login"


@pytest.mark.anyio
async def test_upload_creates_import_when_auth_is_disabled_for_tests(tmp_path):
    app = create_app(data_dir=tmp_path, auth_required=False, connectors=[StubConnector()])
    csv_file = b"name,isin\nFund A,FR0000988040\n"

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/imports",
            files={"file": ("portfolio.csv", csv_file, "text/csv")},
            follow_redirects=False,
        )

    assert response.status_code == 303
    assert response.headers["location"].startswith("/imports/")
    assert any(Path(tmp_path, "exports").glob("*.xlsx"))
    assert app.state.storage.get_fund_by_isin("FR0000988040").name == "Fund A"


@pytest.mark.anyio
async def test_completed_import_can_be_deleted(tmp_path):
    app = create_app(data_dir=tmp_path, auth_required=False, connectors=[StubConnector()])
    csv_file = b"name,isin\nFund A,FR0000988040\n"

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        created = await client.post(
            "/api/imports",
            files={"file": ("portfolio.csv", csv_file, "text/csv")},
        )
        job_id = created.json()["id"]
        deleted = await client.delete(f"/api/imports/{job_id}")
        listed = await client.get("/api/imports")

    assert deleted.status_code == 204
    assert listed.json() == []


@pytest.mark.anyio
async def test_api_import_keeps_the_selected_enrichment_mode(tmp_path):
    app = create_app(data_dir=tmp_path, auth_required=False, connectors=[])

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        created = await client.post(
            "/api/imports",
            files={"file": ("portfolio.csv", b"isin\nFR0000988040\n", "text/csv")},
            data={"enrichment_mode": "boursorama"},
        )

    assert created.status_code == 200
    assert created.json()["enrichment_mode"] == "boursorama"


@pytest.mark.anyio
async def test_running_import_can_be_paused_then_deleted(tmp_path):
    app = create_app(data_dir=tmp_path, auth_required=False, connectors=[])
    job = app.state.storage.create_job("portfolio.csv", b"isin\nFR0000988040\n")
    app.state.storage.update_job(job.id, status="running", progress=25)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        paused = await client.post(f"/api/imports/{job.id}/pause")
        deleted = await client.delete(f"/api/imports/{job.id}")

    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    assert deleted.status_code == 204


@pytest.mark.anyio
async def test_paused_import_can_be_resumed(tmp_path):
    app = create_app(data_dir=tmp_path, auth_required=False, connectors=[])
    job = app.state.storage.create_job("portfolio.csv", b"name,isin\nFund A,FR0000988040\n")
    app.state.storage.update_job(job.id, status="running", progress=25)
    app.state.storage.pause_job(job.id)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resumed = await client.post(f"/api/imports/{job.id}/resume")
        listed = await client.get("/api/imports")

    assert resumed.status_code == 200
    assert resumed.json()["status"] == "pending"
    assert listed.json()[0]["status"] == "succeeded"


@pytest.mark.anyio
async def test_login_redirects_to_oidc_start_when_provider_is_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("OIDC_ISSUER_URL", "https://keycloak.example.test/realms/finance")
    monkeypatch.setenv("OIDC_CLIENT_ID", "finance-advisor")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", "secret")
    app = create_app(data_dir=tmp_path, auth_required=True)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/login", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/oidc/start"


def test_permissions_are_derived_from_keycloak_groups():
    mapping = {
        "/finance-admin": frozenset({"imports:read", "imports:write"}),
        "/finance-viewer": frozenset({"imports:read"}),
    }

    assert permissions_for_groups(["/finance-viewer"], mapping) == {"imports:read"}
    assert permissions_for_groups(["/unknown"], mapping) == set()


def test_user_is_built_from_oidc_claims():
    user = user_from_claims(
        {
            "sub": "keycloak-user-id",
            "email": "user@example.test",
            "groups": ["/finance-viewer"],
        },
        {"/finance-viewer": frozenset({"imports:read"})},
    )

    assert user.sub == "keycloak-user-id"
    assert user.groups == ["/finance-viewer"]
    assert user.permissions == {"imports:read"}
