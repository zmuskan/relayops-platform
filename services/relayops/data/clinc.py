"""CLINC150 (`plus` config): out-of-scope queries used as out-of-domain test texts."""

from collections.abc import Callable
from pathlib import Path

import pyarrow.parquet as pq

from relayops.data.pinned import download_pinned, http_get

REVISION = "155b9c710419136e17307b80d0a13e68cd46b4ec"
URL_TEMPLATE = (
    "https://huggingface.co/datasets/clinc/clinc_oos/resolve/{revision}"
    "/plus/{split}-00000-of-00001.parquet"
)
EXPECTED_SHA256 = {
    "train": "30188119cf9f86fc9db27e1c22442d091cb5cb0913c9496f945fe11e7a02a28f",
    "validation": "fbd545b46c611c4a7ba4b48cae6c7f09bb5b59f33ff56206ad1cd366c85cdfaa",
    "test": "3e60e45b25bf86543aa5df8ba4fcc674114164e6184f0197690648c2908d0102",
}
OOS_INTENT = 42  # index of the 'oos' label in the `plus` config
LICENCE = "CC BY 3.0"
ATTRIBUTION = (
    "CLINC150 (Larson et al., 2019, 'An Evaluation Dataset for Intent Classification and "
    f"Out-of-Scope Prediction'), licence {LICENCE}, revision {REVISION}."
)


def download(dest: Path, fetch: Callable[[str], bytes] = http_get) -> dict[str, Path]:
    """Return local parquet paths for each split, verified against the pinned hashes."""
    files = {
        split: (URL_TEMPLATE.format(revision=REVISION, split=split), digest)
        for split, digest in EXPECTED_SHA256.items()
    }
    return download_pinned(files, dest, fetch)


def load_oos(path: Path) -> list[str]:
    """Texts whose intent is the out-of-scope label."""
    table = pq.read_table(path)
    texts = table.column("text").to_pylist()
    intents = table.column("intent").to_pylist()
    return [t for t, i in zip(texts, intents, strict=True) if i == OOS_INTENT]
