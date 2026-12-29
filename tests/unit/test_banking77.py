import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from relayops.core.config import load_data_settings
from relayops.data import banking77
from relayops.data.banking77 import (
    DatasetIntegrityError,
    check_labels_match_committed,
    download,
    read_label_names,
    render_report,
    validate,
)

LABELS = ["card_arrival", "lost_or_stolen_card"]


def test_validate_counts_rows_and_labels() -> None:
    train = [("where is my card", 0), ("card lost", 1), ("card not here", 0)]
    test = [("my card is missing", 1)]

    report = validate(train, test, LABELS)

    assert report.train_rows == 3
    assert report.test_rows == 1
    assert report.label_count == 2
    assert report.train_per_label == (1, 1, 2)  # min, median, max
    assert report.test_per_label == (0, 0, 1)


def test_validate_flags_cross_split_duplicates() -> None:
    train = [("same text", 0), ("other", 1)]
    test = [("Same Text ", 0)]

    report = validate(train, test, LABELS)

    assert report.cross_split_duplicates == 1
    assert report.train_duplicates == 0


def test_validate_flags_empty_text() -> None:
    train = [("   ", 0), ("", 1), ("ok", 0)]

    report = validate(train, [], LABELS)

    assert report.empty_texts == 2


def fake_hashes(monkeypatch: pytest.MonkeyPatch, payloads: dict[str, bytes]) -> None:
    hashes = {split: hashlib.sha256(data).hexdigest() for split, data in payloads.items()}
    monkeypatch.setattr(banking77, "EXPECTED_SHA256", hashes)


def test_cached_file_with_matching_hash_is_not_refetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payloads = {"train": b"train-bytes", "test": b"test-bytes"}
    fake_hashes(monkeypatch, payloads)
    for split, data in payloads.items():
        (tmp_path / f"{split}.parquet").write_bytes(data)
    calls: list[str] = []

    def fetch(url: str) -> bytes:
        calls.append(url)
        return b"unexpected"

    paths = download(tmp_path, fetch)

    assert calls == []
    assert paths["train"].read_bytes() == b"train-bytes"


def test_corrupt_cache_is_refetched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payloads = {"train": b"train-bytes", "test": b"test-bytes"}
    fake_hashes(monkeypatch, payloads)
    (tmp_path / "train.parquet").write_bytes(b"corrupt")
    (tmp_path / "test.parquet").write_bytes(payloads["test"])
    calls: list[str] = []

    def fetch(url: str) -> bytes:
        calls.append(url)
        return payloads["train"]

    paths = download(tmp_path, fetch)

    assert len(calls) == 1
    assert "train-00000-of-00001.parquet" in calls[0]
    assert banking77.REVISION in calls[0]
    assert paths["train"].read_bytes() == b"train-bytes"


def test_hash_mismatch_after_fetch_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_hashes(monkeypatch, {"train": b"expected", "test": b"expected"})

    with pytest.raises(DatasetIntegrityError):
        download(tmp_path, lambda _url: b"tampered")

    assert not (tmp_path / "train.parquet").exists()


def test_render_report_mentions_revision_and_licence() -> None:
    report = validate([("a", 0)], [("b", 1)], LABELS)

    text = render_report(report)

    assert banking77.REVISION in text
    assert "CC BY 4.0" in text


def split_with_labels(path: Path, names: object) -> Path:
    """A parquet split whose schema metadata names its labels the way Hugging Face writes it."""
    info = {"info": {"features": {"label": {"names": names, "_type": "ClassLabel"}}}}
    table = pa.table({"text": ["hello"], "label": [0]})
    pq.write_table(table.replace_schema_metadata({"huggingface": json.dumps(info)}), path)
    return path


def test_read_label_names_accepts_77_unique_names(tmp_path: Path) -> None:
    names = [f"label_{i}" for i in range(77)]

    assert read_label_names(split_with_labels(tmp_path / "t.parquet", names)) == names


@pytest.mark.parametrize(
    "names",
    [
        ["only_one"],
        [f"label_{i}" for i in range(76)] + ["label_0"],
        [f"label_{i}" for i in range(76)] + [""],
        [f"label_{i}" for i in range(76)] + [5],
        None,
    ],
)
def test_read_label_names_rejects_bad_metadata(tmp_path: Path, names: object) -> None:
    with pytest.raises(DatasetIntegrityError):
        read_label_names(split_with_labels(tmp_path / "t.parquet", names))


def test_read_label_names_rejects_a_split_without_metadata(tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"text": ["hello"], "label": [0]}), path)

    with pytest.raises(DatasetIntegrityError):
        read_label_names(path)


def test_check_labels_match_committed_raises_on_mismatch(tmp_path: Path) -> None:
    committed = tmp_path / "banking77_labels.json"
    committed.write_text(json.dumps(["a", "b"]), encoding="utf-8")

    with pytest.raises(DatasetIntegrityError):
        check_labels_match_committed(["a", "c"], committed)


def test_check_labels_match_committed_allows_missing_or_equal(tmp_path: Path) -> None:
    committed = tmp_path / "banking77_labels.json"

    check_labels_match_committed(["a"], committed)  # nothing committed yet
    committed.write_text(json.dumps(["a"]), encoding="utf-8")
    check_labels_match_committed(["a"], committed)


def test_data_dir_resolves_without_database_urls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for key in ("OWNER_DATABASE_URL", "RELAY_APP_PASSWORD"):
        monkeypatch.delenv(f"RELAYOPS_{key}", raising=False)
    monkeypatch.setenv("RELAYOPS_DATA_DIR", str(tmp_path))

    settings = load_data_settings(env_file=None)

    assert settings.data_dir == tmp_path
