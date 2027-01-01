from fastapi.testclient import TestClient

from relayops.api.app import create_app
from relayops.db.engine import DatabaseUnavailable


def _ping_ok() -> None:
    return None


def _ping_down() -> None:
    raise DatabaseUnavailable("secret host details")


def test_health_ok_when_db_pings() -> None:
    response = TestClient(create_app(_ping_ok), base_url="http://localhost").get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok", "model": "not_loaded"}


def test_health_degraded_when_db_unavailable() -> None:
    response = TestClient(create_app(_ping_down), base_url="http://localhost").get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "db": "unavailable", "model": "not_loaded"}
