import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from relayops.ml.finetune import FineTunedMiniLM, TrainingError

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


def _model(**kwargs: object) -> FineTunedMiniLM:
    params: dict[str, object] = {
        "model_name": MODEL_NAME,
        "revision": "main",
        "seed": 0,
        "n_labels": 2,
    }
    params.update(kwargs)
    return FineTunedMiniLM(**params)  # type: ignore[arg-type]


def test_refuses_cpu_without_allow_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)

    with pytest.raises(TrainingError, match="CUDA"):
        _model().fit(["a", "b"], [0, 1])


def test_nan_loss_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    import relayops.ml.finetune as finetune

    class _Stub:
        def to(self, *_: object, **__: object) -> "_Stub":
            return self

        def train(self) -> None: ...

        def parameters(self) -> list[object]:
            return []

    monkeypatch.setattr(finetune, "_load_for_training", lambda *a, **k: (_Stub(), _Stub()))
    monkeypatch.setattr(finetune, "_make_optimizer", lambda *a, **k: (_Stub(), _Stub()))
    monkeypatch.setattr(finetune, "_train_step", lambda *a, **k: float("nan"))
    monkeypatch.setattr(finetune, "_encode_batch", lambda *a, **k: {})

    with pytest.raises(TrainingError, match="NaN"):
        _model(allow_cpu=True, device="cpu").fit(["a", "b"], [0, 1])


def test_importing_module_does_not_import_torch() -> None:
    code = "import sys, relayops.ml.finetune; assert 'torch' not in sys.modules"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


@pytest.mark.slow
def test_tiny_finetune_smoke(tmp_path: Path) -> None:
    texts = [f"good great nice {i}" for i in range(10)] + [f"bad awful poor {i}" for i in range(10)]
    labels = [0] * 10 + [1] * 10
    epochs_seen: list[tuple[int, float]] = []
    model = _model(
        epochs=1,
        batch_size=8,
        device="cpu",
        allow_cpu=True,
        on_epoch_end=lambda epoch, loss: epochs_seen.append((epoch, loss)),
    )

    model.fit(texts, labels)
    before = model.logits(texts)
    model.save(tmp_path)
    after = FineTunedMiniLM.load(tmp_path).logits(texts)

    assert before.shape == (20, 2)
    assert before.dtype == np.float64
    assert len(epochs_seen) == 1
    np.testing.assert_allclose(before, after, atol=1e-5)
