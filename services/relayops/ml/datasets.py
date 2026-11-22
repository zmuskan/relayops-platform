"""Training splits, out-of-domain sets and scenario evaluation texts (all deterministic)."""

import hashlib
import json
import random
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from relayops.data import clinc
from relayops.data.fixtures import build_population
from relayops.data.pinned import normalise_text
from relayops.data.scenarios import add_scenarios

SPLIT_SEED = 20261122
CALIB_FRACTION = 0.1
VAL_FRACTION = 0.1
REPO_ROOT = Path(__file__).resolve().parents[3]
HANDWRITTEN_PATH = REPO_ROOT / "data" / "ood" / "handwritten.txt"
SCENARIO_INTENTS_PATH = REPO_ROOT / "data" / "eval" / "scenario_intents.json"
SCENARIO_CUSTOMERS = 50  # scenario facts do not depend on population size; keep it fast


@dataclass(frozen=True)
class Split:
    texts: tuple[str, ...]
    labels: tuple[int, ...]


def _part_sizes(group_count: int) -> tuple[int, int]:
    """(calib, val) group counts for one label; at least one each when there are 3+ groups."""
    if group_count < 3:
        return 0, 0
    calib = max(1, round(group_count * CALIB_FRACTION))
    val = max(1, round(group_count * VAL_FRACTION))
    return calib, val


def split_train(
    texts: list[str], labels: list[int], seed: int = SPLIT_SEED
) -> tuple[Split, Split, Split]:
    """Stratified fit / calib / val split (80/10/10) that keeps duplicate texts together.

    Rows are grouped by normalised text so a duplicate never lands in two parts
    (that would leak). Groups are stratified by the label of their first row.
    """
    groups: dict[str, list[int]] = {}
    for index, text in enumerate(texts):
        groups.setdefault(normalise_text(text), []).append(index)
    by_label: dict[int, list[list[int]]] = defaultdict(list)
    for rows in groups.values():
        by_label[labels[rows[0]]].append(rows)

    rng = random.Random(seed)
    parts: tuple[list[int], list[int], list[int]] = ([], [], [])  # fit, calib, val
    for label in sorted(by_label):
        label_groups = by_label[label]
        rng.shuffle(label_groups)
        calib_n, val_n = _part_sizes(len(label_groups))
        buckets = (
            label_groups[calib_n + val_n :],
            label_groups[:calib_n],
            label_groups[calib_n : calib_n + val_n],
        )
        for part, bucket in zip(parts, buckets, strict=True):
            part.extend(row for rows in bucket for row in rows)
    return tuple(  # type: ignore[return-value]
        Split(
            tuple(texts[i] for i in sorted(part)),
            tuple(labels[i] for i in sorted(part)),
        )
        for part in parts
    )


def test_without_train_duplicates(train: Split, test: Split) -> Split:
    """Drop test rows whose case/space-folded text also appears in train."""
    seen = {normalise_text(t) for t in train.texts}
    kept = [
        (t, y)
        for t, y in zip(test.texts, test.labels, strict=True)
        if normalise_text(t) not in seen
    ]
    return Split(tuple(t for t, _ in kept), tuple(y for _, y in kept))


def split_handwritten(lines: list[str]) -> tuple[list[str], list[str]]:
    """Even sha256 first byte -> tune, odd -> held-out; independent of line order or edits."""
    tune: list[str] = []
    held: list[str] = []
    for line in lines:
        digest = hashlib.sha256(line.encode("utf-8")).digest()
        (tune if digest[-1] % 2 == 0 else held).append(line)
    return tune, held


def _unique(texts: list[str], exclude: set[str]) -> list[str]:
    """Keep first occurrence of each normalised text, skipping any in `exclude`."""
    seen = set(exclude)
    kept: list[str] = []
    for text in texts:
        key = normalise_text(text)
        if key and key not in seen:
            seen.add(key)
            kept.append(text)
    return kept


def ood_sets(
    clinc_dir: Path, handwritten_path: Path = HANDWRITTEN_PATH
) -> tuple[list[str], list[str]]:
    """(tune, held-out) out-of-domain texts.

    Tune = CLINC train+validation oos + handwritten (even hash). Held-out = CLINC test oos
    + handwritten (odd hash), minus anything whose folded text is already in tune.
    """
    handwritten = [
        line.strip()
        for line in handwritten_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    hand_tune, hand_held = split_handwritten(handwritten)
    tune_raw = (
        clinc.load_oos(clinc_dir / "train.parquet")
        + clinc.load_oos(clinc_dir / "validation.parquet")
        + hand_tune
    )
    held_raw = clinc.load_oos(clinc_dir / "test.parquet") + hand_held
    tune = _unique(tune_raw, set())
    held = _unique(held_raw, {normalise_text(t) for t in tune})
    return tune, held


def scenario_eval() -> list[tuple[str, str]]:
    """(open-ticket first message, expected workflow) for the ten scenario customers."""
    expected: dict[str, str] = json.loads(SCENARIO_INTENTS_PATH.read_text(encoding="utf-8"))
    ds = add_scenarios(build_population(customers=SCENARIO_CUSTOMERS))
    customer_ids = {c.customer_code: c.id for c in ds.customers}
    rows: list[tuple[str, str]] = []
    for code, workflow in expected.items():
        open_ticket = next(
            t for t in ds.tickets if t.customer_id == customer_ids[code] and t.status == "open"
        )
        first = min(
            (m for m in ds.ticket_messages if m.ticket_id == open_ticket.id), key=lambda m: m.id
        )
        rows.append((first.body, workflow))
    return rows
