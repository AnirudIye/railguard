from fastapi.testclient import TestClient

from registry_api.app import create_app
from rg_common.settings import Settings


def test_healthz_returns_ok(settings: Settings) -> None:
    response = TestClient(create_app(settings)).get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
