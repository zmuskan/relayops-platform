import hashlib
from pathlib import Path

import pytest

from relayops.data.pinned import DatasetIntegrityError, download_pinned, normalise_text


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_download_pinned_writes_verified_files(tmp_path: Path) -> None:
    files = {"a": ("http://x/a", sha(b"AAA"))}

    paths = download_pinned(files, tmp_path, lambda _url: b"AAA")

    assert paths["a"].read_bytes() == b"AAA"
    assert paths["a"].name == "a.parquet"


def test_download_pinned_skips_fetch_for_valid_cache(tmp_path: Path) -> None:
    (tmp_path / "a.parquet").write_bytes(b"AAA")
    calls: list[str] = []

    def fetch(url: str) -> bytes:
        calls.append(url)
        return b"nope"

    download_pinned({"a": ("http://x/a", sha(b"AAA"))}, tmp_path, fetch)

    assert calls == []


def test_download_pinned_rejects_hash_mismatch_and_leaves_no_file(tmp_path: Path) -> None:
    with pytest.raises(DatasetIntegrityError):
        download_pinned({"a": ("http://x/a", sha(b"AAA"))}, tmp_path, lambda _url: b"BBB")

    assert not (tmp_path / "a.parquet").exists()


def test_normalise_text_folds_case_and_spaces() -> None:
    assert normalise_text("  Hello   WORLD ") == "hello world"
