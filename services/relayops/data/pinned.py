"""Shared helpers for datasets downloaded at a pinned revision and SHA-256 checked."""

import hashlib
import urllib.request
from collections.abc import Callable
from pathlib import Path

HTTP_TIMEOUT_SECONDS = 60


class DatasetIntegrityError(ValueError):
    """Downloaded data does not match what was pinned or committed."""


def http_get(url: str) -> bytes:
    """Plain stdlib GET; kept tiny so tests can swap in a fake."""
    with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310
        data: bytes = response.read()
    return data


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalise_text(text: str) -> str:
    """Case and whitespace folding: the one definition of 'same text' for duplicate checks."""
    return " ".join(text.lower().split())


def download_pinned(
    files: dict[str, tuple[str, str]],
    dest: Path,
    fetch: Callable[[str], bytes] = http_get,
    suffix: str = ".parquet",
) -> dict[str, Path]:
    """Return local paths by name; reuse a cached file only if its hash matches.

    `files` maps name -> (url, expected sha256). A fetched file is written only after
    its hash verifies, so a tampered download never lands on disk.
    """
    dest.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for name, (url, expected) in files.items():
        path = dest / f"{name}{suffix}"
        paths[name] = path
        if path.exists() and sha256_hex(path.read_bytes()) == expected:
            continue
        data = fetch(url)
        if sha256_hex(data) != expected:
            raise DatasetIntegrityError(f"{name} split does not match pinned SHA-256")
        temp = path.with_suffix(f"{suffix}.tmp")
        temp.write_bytes(data)
        temp.replace(path)
    return paths
