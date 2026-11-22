import hashlib
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from relayops.data import clinc
from relayops.data.pinned import DatasetIntegrityError


def test_clinc_pins_revision_and_three_splits() -> None:
    assert clinc.REVISION == "155b9c710419136e17307b80d0a13e68cd46b4ec"
    assert set(clinc.EXPECTED_SHA256) == {"train", "validation", "test"}
    assert all(len(h) == 64 for h in clinc.EXPECTED_SHA256.values())
    assert clinc.OOS_INTENT == 42


def test_download_fetches_plus_config_at_pinned_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = b"bytes"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(clinc, "EXPECTED_SHA256", {"train": digest})
    calls: list[str] = []

    def fetch(url: str) -> bytes:
        calls.append(url)
        return payload

    clinc.download(tmp_path, fetch)

    assert len(calls) == 1
    assert clinc.REVISION in calls[0]
    assert "/plus/train-00000-of-00001.parquet" in calls[0]


def test_download_hash_mismatch_raises(tmp_path: Path) -> None:
    with pytest.raises(DatasetIntegrityError):
        clinc.download(tmp_path, lambda _url: b"tampered")


def test_load_oos_returns_only_intent_42(tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(
        pa.table({"text": ["a", "b", "c"], "intent": [1, 42, 42]}),
        path,
    )

    assert clinc.load_oos(path) == ["b", "c"]


def test_attribution_names_licence() -> None:
    assert "CC BY 3.0" in clinc.ATTRIBUTION
