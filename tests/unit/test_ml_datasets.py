import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from relayops.data.pinned import normalise_text
from relayops.ml import datasets
from relayops.ml.datasets import (
    HANDWRITTEN_PATH,
    Split,
    ood_sets,
    scenario_eval,
    split_handwritten,
    split_train,
)


def synthetic(labels: int = 5, per_label: int = 40) -> tuple[list[str], list[int]]:
    texts = [f"label {k} sample {i}" for k in range(labels) for i in range(per_label)]
    ys = [k for k in range(labels) for _ in range(per_label)]
    return texts, ys


def test_split_is_disjoint_and_covers_train() -> None:
    texts, ys = synthetic()

    parts = split_train(texts, ys)

    seen = [t for p in parts for t in p.texts]
    assert sorted(seen) == sorted(texts)
    assert len(set(seen)) == len(seen)


def test_split_sizes_are_roughly_80_10_10() -> None:
    texts, ys = synthetic()

    fit, calib, val = split_train(texts, ys)

    assert (len(fit.texts), len(calib.texts), len(val.texts)) == (160, 20, 20)


def test_no_normalised_text_in_two_parts() -> None:
    texts, ys = synthetic(per_label=30)
    texts += [t.upper() + "  " for t in texts[:60]]  # case/space duplicates
    ys += ys[:60]

    parts = split_train(texts, ys)

    sets = [{normalise_text(t) for t in p.texts} for p in parts]
    assert not (sets[0] & sets[1] or sets[0] & sets[2] or sets[1] & sets[2])


def test_split_is_stratified() -> None:
    texts, ys = synthetic()

    parts = split_train(texts, ys)

    for part in parts:
        assert set(part.labels) == set(ys)


def test_split_is_deterministic() -> None:
    texts, ys = synthetic()

    assert split_train(texts, ys) == split_train(texts, ys)


def test_split_changes_with_seed() -> None:
    texts, ys = synthetic()

    assert split_train(texts, ys, seed=1) != split_train(texts, ys, seed=2)


def test_test_without_duplicates_removes_exact_folded_matches() -> None:
    train = Split(("Card  lost", "other"), (0, 1))
    test = Split(("card lost", "new text", "OTHER "), (0, 1, 1))

    result = datasets.test_without_train_duplicates(train, test)

    assert result == Split(("new text",), (1,))


def test_handwritten_file_has_at_least_80_unique_lines() -> None:
    lines = [x for x in HANDWRITTEN_PATH.read_text(encoding="utf-8").splitlines() if x.strip()]

    assert len(set(lines)) >= 80


def test_split_handwritten_uses_hash_parity_not_position() -> None:
    lines = [f"line {i}" for i in range(50)]

    tune, held = split_handwritten(lines)
    tune_rev, held_rev = split_handwritten(list(reversed(lines)))

    assert set(tune) == set(tune_rev)
    assert set(held) == set(held_rev)
    assert tune and held
    assert not set(tune) & set(held)


def write_clinc(path: Path, rows: list[tuple[str, int]]) -> None:
    pq.write_table(pa.table({"text": [r[0] for r in rows], "intent": [r[1] for r in rows]}), path)


def test_ood_sets_are_disjoint_and_nonempty(tmp_path: Path) -> None:
    write_clinc(tmp_path / "train.parquet", [("tell me a joke", 42), ("card", 1)])
    write_clinc(tmp_path / "validation.parquet", [("who won the game", 42)])
    write_clinc(tmp_path / "test.parquet", [("Tell me a JOKE", 42), ("sing a song", 42)])

    tune, held = ood_sets(tmp_path)

    assert tune and held
    assert not {normalise_text(t) for t in tune} & {normalise_text(t) for t in held}
    assert "sing a song" in held
    assert "tell me a joke" in tune


def test_scenario_eval_covers_all_ten() -> None:
    rows = scenario_eval()

    assert len(rows) == 10
    assert all(text.strip() for text, _ in rows)
    assert {w for _, w in rows} == {
        "failed_transfer",
        "pending_transfer",
        "duplicate_charge",
        "card_problem",
        "dispute",
    }


def test_scenario_eval_uses_open_ticket_text() -> None:
    texts = [t for t, _ in scenario_eval()]

    assert "I don't recognise a ₹6,000 card payment from 12 August." in texts


def test_scenario_intents_file_keys_are_the_ten_customers() -> None:
    data = json.loads(datasets.SCENARIO_INTENTS_PATH.read_text(encoding="utf-8"))

    assert sorted(data) == [f"CUST-90{n:02d}" for n in range(1, 11)]
