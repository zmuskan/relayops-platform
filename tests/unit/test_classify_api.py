from collections.abc import Sequence

import numpy as np
from fastapi.testclient import TestClient

from relayops.api.app import create_app
from relayops.ml.artifact import ModelMetadata
from relayops.ml.inference import IntentClassifier

LABELS = ["failed_transfer", "card_arrival", "age_limit", "refund_not_showing_up"]


class FakeModel:
    name = "fake"

    def fit(self, texts: Sequence[str], labels: Sequence[int]) -> None:
        raise NotImplementedError

    def logits(self, texts: Sequence[str]) -> np.ndarray:
        return np.tile(np.array([5.0, 3.0, 1.0, 0.0]), (len(texts), 1))


def _classifier() -> IntentClassifier:
    meta = ModelMetadata("fake", LABELS, 1.0, 0.5, 1, {}, "x", "r", "2026-11-22T00:00:00+00:00")
    return IntentClassifier(FakeModel(), meta)


def _ok() -> None:
    return None


def _client(classifier: IntentClassifier | None) -> TestClient:
    return TestClient(create_app(_ok, classifier), base_url="http://localhost")


def test_classify_returns_contract_shape() -> None:
    response = _client(_classifier()).post("/classify", json={"text": "  my transfer failed "})

    body = response.json()
    assert response.status_code == 200
    assert set(body) == {"intent", "workflow", "confidence", "top3", "uncertain"}
    assert body["intent"] == "failed_transfer"
    assert body["workflow"] == "failed_transfer"
    assert len(body["top3"]) == 3
    assert set(body["top3"][0]) == {"intent", "confidence"}
    assert body["uncertain"] is False


def test_classify_rejects_empty_and_too_long() -> None:
    client = _client(_classifier())

    assert client.post("/classify", json={"text": "   "}).status_code == 422
    assert client.post("/classify", json={"text": "a" * 2001}).status_code == 422
    assert client.post("/classify", json={"text": "a" * 2000}).status_code == 200


def test_classify_rejects_non_string() -> None:
    client = _client(_classifier())

    assert client.post("/classify", json={"text": 5}).status_code == 422
    assert client.post("/classify", json={}).status_code == 422


def test_classify_503_when_model_not_loaded() -> None:
    response = _client(None).post("/classify", json={"text": "hello"})

    assert response.status_code == 503
    assert response.json() == {"detail": "intent model not loaded"}


def test_health_reports_model_status() -> None:
    assert _client(_classifier()).get("/health").json() == {
        "status": "ok",
        "db": "ok",
        "model": "ok",
    }
    missing = _client(None).get("/health")
    assert missing.status_code == 200
    assert missing.json() == {"status": "ok", "db": "ok", "model": "not_loaded"}
