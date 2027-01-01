from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from relayops.api.app import create_app
from relayops.db.engine import ping

pytestmark = pytest.mark.integration


def test_health_against_neon_as_relay_app(role_engine: Callable[[str], Engine]) -> None:
    app = create_app(lambda: ping(role_engine("relay_app")))

    response = TestClient(app, base_url="http://localhost").get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "db": "ok", "model": "not_loaded"}
