"""Download, verify and validate the BANKING77 dataset (pinned revision, SHA-256 checked)."""

import hashlib
import json
import statistics
import urllib.request
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

from relayops.core.config import load_data_settings

REVISION = "1846984189f2bc0ac51c6fc3a600fa9e1714e0c6"
URL_TEMPLATE = (
    "https://huggingface.co/datasets/PolyAI/banking77/resolve/{revision}"
    "/data/{split}-00000-of-00001.parquet"
)
LABELS_URL = "https://datasets-server.huggingface.co/info?dataset=PolyAI/banking77"
EXPECTED_SHA256 = {
    "train": "8dc89b87a188509c42cce5a086e8f7c1ff4a225bdd9ae3f23e6cdfa5806e363a",
    "test": "1f40f777c33f0edfa6c530ff84fe2878db6490838c12d22d036f626948905341",
}
LICENCE = "CC BY 4.0"
REPORT_DIR = Path(__file__).resolve().parents[3] / "reports" / "phase2"
HTTP_TIMEOUT_SECONDS = 60
LABEL_COUNT = 77
LABELS_FILE = REPORT_DIR / "banking77_labels.json"


class DatasetIntegrityError(ValueError):
    """Downloaded data does not match what was pinned or committed."""


@dataclass(frozen=True)
class ValidationReport:
    train_rows: int
    test_rows: int
    label_count: int
    train_per_label: tuple[int, int, int]  # min, median, max
    test_per_label: tuple[int, int, int]
    empty_texts: int
    train_duplicates: int
    test_duplicates: int
    cross_split_duplicates: int
    length_percentiles: dict[str, int]  # characters: p50, p95, max
    sha256: dict[str, str] = field(default_factory=dict)
    downloaded_on: str = ""


def http_get(url: str) -> bytes:
    """Plain stdlib GET; kept tiny so tests can swap in a fake."""
    with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_SECONDS) as response:  # noqa: S310
        data: bytes = response.read()
    return data


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def download(dest: Path, fetch: Callable[[str], bytes] = http_get) -> dict[str, Path]:
    """Return local parquet paths; reuse a cached file only if its hash matches."""
    dest.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for split, expected in EXPECTED_SHA256.items():
        path = dest / f"{split}.parquet"
        paths[split] = path
        if path.exists() and _sha256(path.read_bytes()) == expected:
            continue
        data = fetch(URL_TEMPLATE.format(revision=REVISION, split=split))
        if _sha256(data) != expected:
            raise DatasetIntegrityError(f"{split} split does not match pinned SHA-256")
        temp = path.with_suffix(".parquet.tmp")
        temp.write_bytes(data)
        temp.replace(path)
    return paths


def fetch_label_names(fetch: Callable[[str], bytes] = http_get) -> list[str]:
    """The 77 intent names, in label-id order."""
    info = json.loads(fetch(LABELS_URL))
    names = info["dataset_info"]["default"]["features"]["label"]["names"]
    valid = (
        isinstance(names, list)
        and len(names) == LABEL_COUNT
        and all(isinstance(n, str) and n.strip() for n in names)
        and len(set(names)) == LABEL_COUNT
    )
    if not valid:
        raise DatasetIntegrityError(f"label names must be {LABEL_COUNT} unique non-empty strings")
    return list(names)


def check_labels_match_committed(labels: list[str], path: Path = LABELS_FILE) -> None:
    """The label endpoint is not pinned, so compare with the committed copy if there is one."""
    if path.exists() and json.loads(path.read_text(encoding="utf-8")) != labels:
        raise DatasetIntegrityError(f"downloaded labels differ from committed {path.name}")


def load_split(path: Path) -> list[tuple[str, int]]:
    """Read (text, label) rows from a parquet split."""
    table = pq.read_table(path)
    texts = table.column("text").to_pylist()
    labels = table.column("label").to_pylist()
    return list(zip(texts, labels, strict=True))


def _normalise(text: str) -> str:
    return " ".join(text.lower().split())


def _per_label_stats(rows: list[tuple[str, int]], label_count: int) -> tuple[int, int, int]:
    counts = Counter(label for _, label in rows)
    values = [counts.get(i, 0) for i in range(label_count)]
    return min(values), int(statistics.median(values)), max(values)


def _percentile(sorted_values: list[int], fraction: float) -> int:
    if not sorted_values:
        return 0
    return sorted_values[min(len(sorted_values) - 1, int(fraction * len(sorted_values)))]


def validate(
    train: list[tuple[str, int]], test: list[tuple[str, int]], labels: list[str]
) -> ValidationReport:
    """Pure checks over both splits; duplicates are compared after case/space folding."""
    train_texts = [_normalise(text) for text, _ in train]
    test_texts = [_normalise(text) for text, _ in test]
    lengths = sorted(len(text) for text, _ in train + test)
    return ValidationReport(
        train_rows=len(train),
        test_rows=len(test),
        label_count=len(labels),
        train_per_label=_per_label_stats(train, len(labels)),
        test_per_label=_per_label_stats(test, len(labels)),
        empty_texts=sum(1 for text, _ in train + test if not text.strip()),
        train_duplicates=len(train_texts) - len(set(train_texts)),
        test_duplicates=len(test_texts) - len(set(test_texts)),
        cross_split_duplicates=len(set(train_texts) & set(test_texts)),
        length_percentiles={
            "p50": _percentile(lengths, 0.5),
            "p95": _percentile(lengths, 0.95),
            "max": lengths[-1] if lengths else 0,
        },
    )


def render_report(r: ValidationReport) -> str:
    """Markdown summary; every number comes from the report object."""
    lines = [
        "# BANKING77 validation",
        "",
        f"- Licence: {LICENCE}",
        f"- Revision: {REVISION}",
        f"- Downloaded: {r.downloaded_on}",
        *(f"- SHA-256 {split}: {digest}" for split, digest in r.sha256.items()),
        "",
        f"- Rows: train {r.train_rows}, test {r.test_rows}",
        f"- Labels: {r.label_count}",
        "- Per-label count (min / median / max): "
        f"train {r.train_per_label[0]} / {r.train_per_label[1]} / {r.train_per_label[2]}, "
        f"test {r.test_per_label[0]} / {r.test_per_label[1]} / {r.test_per_label[2]}",
        f"- Empty or whitespace texts: {r.empty_texts}",
        f"- Duplicates within train: {r.train_duplicates}",
        f"- Duplicates within test: {r.test_duplicates}",
        f"- Duplicate texts across train and test: {r.cross_split_duplicates}",
        "- Text length in characters: "
        f"p50 {r.length_percentiles['p50']}, p95 {r.length_percentiles['p95']}, "
        f"max {r.length_percentiles['max']}",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    """Download, validate, write both report files, print a 3-line summary."""
    settings = load_data_settings()
    paths = download(settings.data_dir / "banking77")
    labels = fetch_label_names()
    train = load_split(paths["train"])
    test = load_split(paths["test"])
    report = replace(
        validate(train, test, labels),
        sha256=dict(EXPECTED_SHA256),
        downloaded_on=datetime.now(UTC).date().isoformat(),
    )
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    check_labels_match_committed(labels)
    (REPORT_DIR / "banking77_validation.md").write_text(render_report(report), encoding="utf-8")
    LABELS_FILE.write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8")
    print(f"rows: train {report.train_rows}, test {report.test_rows}, labels {report.label_count}")
    print(f"empty texts: {report.empty_texts}, train dups: {report.train_duplicates}")
    print(f"test dups: {report.test_duplicates}, cross-split dups: {report.cross_split_duplicates}")


if __name__ == "__main__":
    main()
