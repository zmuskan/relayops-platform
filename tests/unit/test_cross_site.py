"""A page on another site must not be able to change anything through a visitor's browser."""

import pytest
from fastapi.testclient import TestClient

from relayops.api.app import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(lambda: None), base_url="http://localhost:8000")


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "null", "http://localhost:9999", "http://localhost:8000.evil.example"],
)
def test_other_origins_are_refused(client: TestClient, origin: str) -> None:
    response = client.post("/classify", json={"text": "hi"}, headers={"Origin": origin})

    assert (response.status_code, response.json()) == (403, {"detail": "cross_site_request"})


@pytest.mark.parametrize("headers", [{}, {"Origin": "http://localhost:8000"}])
def test_our_own_pages_and_programs_pass(client: TestClient, headers: dict[str, str]) -> None:
    # 503: the request got past the check, and no classifier is loaded.
    assert client.post("/classify", json={"text": "hi"}, headers=headers).status_code == 503


def test_reading_is_not_restricted(client: TestClient) -> None:
    assert client.get("/health", headers={"Origin": "https://evil.example"}).status_code == 200


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_a_foreign_name_for_this_machine_is_refused(method: str) -> None:
    """DNS rebinding: a page re-points its own name here, so its Origin and Host agree."""
    page = "http://attacker.example:8000"
    client = TestClient(create_app(lambda: None), base_url=page)

    path = "/health" if method == "GET" else "/classify"
    response = client.request(method, path, headers={"Origin": page})

    assert response.status_code == 400
