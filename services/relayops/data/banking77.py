"""Download, verify and validate the BANKING77 dataset (pinned revision, SHA-256 checked)."""

import json
import statistics
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

from relayops.core.config import load_data_settings
from relayops.data import clinc
from relayops.data.pinned import (
    DatasetIntegrityError,
    download_pinned,
    http_get,
    normalise_text,
)

# Re-exported: callers and tests import these from here (kept since Phase 2).
__all__ = ["DatasetIntegrityError", "download", "http_get", "load_split", "validate"]

REVISION = "1846984189f2bc0ac51c6fc3a600fa9e1714e0c6"
URL_TEMPLATE = (
    "https://huggingface.co/datasets/PolyAI/banking77/resolve/{revision}"
    "/data/{split}-00000-of-00001.parquet"
)
EXPECTED_SHA256 = {
    "train": "8dc89b87a188509c42cce5a086e8f7c1ff4a225bdd9ae3f23e6cdfa5806e363a",
    "test": "1f40f777c33f0edfa6c530ff84fe2878db6490838c12d22d036f626948905341",
}
LICENCE = "CC BY 4.0"
REPORT_DIR = Path(__file__).resolve().parents[3] / "reports" / "phase2"
LABEL_COUNT = 77
LABELS_FILE = REPORT_DIR / "banking77_labels.json"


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


def download(dest: Path, fetch: Callable[[str], bytes] = http_get) -> dict[str, Path]:
    """Return local parquet paths; reuse a cached file only if its hash matches."""
    files = {
        split: (URL_TEMPLATE.format(revision=REVISION, split=split), digest)
        for split, digest in EXPECTED_SHA256.items()
    }
    return download_pinned(files, dest, fetch)


def read_label_names(path: Path) -> list[str]:
    """The 77 intent names in label-id order, from a split whose SHA-256 was verified."""
    raw = (pq.read_schema(path).metadata or {}).get(b"huggingface")
    if raw is None:
        raise DatasetIntegrityError(f"{path.name} has no label names")
    names = json.loads(raw)["info"]["features"]["label"]["names"]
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
    """Training reads the committed copy, so it must equal the dataset's own names."""
    if path.exists() and json.loads(path.read_text(encoding="utf-8")) != labels:
        raise DatasetIntegrityError(f"downloaded labels differ from committed {path.name}")


def load_split(path: Path) -> list[tuple[str, int]]:
    """Read (text, label) rows from a parquet split."""
    table = pq.read_table(path)
    texts = table.column("text").to_pylist()
    labels = table.column("label").to_pylist()
    return list(zip(texts, labels, strict=True))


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
    train_texts = [normalise_text(text) for text, _ in train]
    test_texts = [normalise_text(text) for text, _ in test]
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
    labels = read_label_names(paths["train"])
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
    clinc_paths = clinc.download(settings.data_dir / "clinc")
    print(f"clinc ({clinc.LICENCE}): " + ", ".join(f"{k} verified" for k in clinc_paths))


if __name__ == "__main__":
    main()
