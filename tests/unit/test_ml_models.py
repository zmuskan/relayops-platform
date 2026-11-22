import sys
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from relayops.ml.models import (
    EmbeddingLogReg,
    FloatArray,
    LogitModel,
    TfidfLinearSVC,
    TfidfLogReg,
)

TEXTS = [
    "what is my account balance",
    "show me the balance on my card",
    "how much money do I have",
    "transfer money to my friend",
    "send funds to another account",
    "please wire cash to savings",
    "my card was lost",
    "I lost my debit card",
    "card stolen block it",
]
LABELS = [0, 0, 0, 1, 1, 1, 2, 2, 2]


def fake_encoder(texts: Sequence[str]) -> FloatArray:
    """Deterministic 4-d features from keywords: enough to separate the 3 labels."""
    keywords = ("balance", "transfer", "card", "money")
    return np.array([[float(k in t) for k in keywords] for t in texts], dtype=np.float64)


def test_tfidf_models_fit_and_return_logits_shape() -> None:
    for model in (TfidfLogReg(seed=0, n_labels=3), TfidfLinearSVC(seed=0, n_labels=3)):
        model.fit(TEXTS, LABELS)
        out = model.logits(TEXTS)
        assert out.shape == (len(TEXTS), 3)
        assert out.dtype == np.float64
        assert list(out.argmax(axis=1)) == LABELS


def test_missing_label_gets_large_negative_column() -> None:
    model = TfidfLogReg(seed=0, n_labels=4)
    model.fit(TEXTS, LABELS)
    out = model.logits(TEXTS)
    assert out.shape == (len(TEXTS), 4)
    assert (out[:, 3] < -1e3).all()


def test_missing_middle_label_keeps_label_index_order() -> None:
    model = TfidfLinearSVC(seed=0, n_labels=3)
    model.fit(TEXTS, [0 if y == 0 else 2 for y in LABELS])
    out = model.logits(TEXTS)
    assert (out[:, 1] < -1e3).all()


def test_model_names() -> None:
    assert TfidfLogReg(seed=0, n_labels=3).name == "tfidf_logreg"
    assert TfidfLinearSVC(seed=0, n_labels=3).name == "tfidf_linearsvc"
    assert EmbeddingLogReg("m", "r", 0, "cpu", 3, encoder=fake_encoder).name == "embedding_logreg"


def test_embedding_model_uses_injected_encoder() -> None:
    calls: list[int] = []

    def counting(texts: Sequence[str]) -> FloatArray:
        calls.append(len(texts))
        return fake_encoder(texts)

    model = EmbeddingLogReg("m", "r", 0, "cpu", 3, encoder=counting)
    model.fit(TEXTS, LABELS)
    out = model.logits(TEXTS)
    assert out.shape == (len(TEXTS), 3)
    assert list(out.argmax(axis=1)) == LABELS
    assert calls == [len(TEXTS)]  # second call on the same list is served from cache


def test_injected_encoder_never_loads_sentence_transformers() -> None:
    # Constructing with an injected encoder never loads sentence_transformers.
    EmbeddingLogReg("m", "r", 0, "cpu", 3, encoder=fake_encoder)
    assert "sentence_transformers" not in sys.modules


def test_models_round_trip_save_load_same_logits(tmp_path: Path) -> None:
    fitted: list[TfidfLogReg | TfidfLinearSVC | EmbeddingLogReg] = [
        TfidfLogReg(seed=0, n_labels=3),
        TfidfLinearSVC(seed=0, n_labels=3),
        EmbeddingLogReg("m", "r", 0, "cpu", 3, encoder=fake_encoder),
    ]
    for model in fitted:
        model.fit(TEXTS, LABELS)
        target = tmp_path / model.name
        model.save(target)
        if isinstance(model, EmbeddingLogReg):
            loaded: LogitModel = EmbeddingLogReg.load(target, encoder=fake_encoder)
        else:
            loaded = type(model).load(target)
        np.testing.assert_allclose(loaded.logits(TEXTS), model.logits(TEXTS))


def test_load_rejects_wrong_kind(tmp_path: Path) -> None:
    model = TfidfLogReg(seed=0, n_labels=3)
    model.fit(TEXTS, LABELS)
    model.save(tmp_path)
    with pytest.raises(ValueError, match="kind"):
        TfidfLinearSVC.load(tmp_path)
