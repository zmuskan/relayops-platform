"""Fine-tuned MiniLM intent classifier (model M4): a plain PyTorch training loop.

No HF Trainer: the loop is short enough to read top to bottom. torch and transformers are
imported inside functions so importing this module stays cheap.
"""

import random
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, Self

import numpy as np

from relayops.ml.models import FloatArray, _read_meta, _write_meta

WARMUP_FRACTION = 0.10


class TrainingError(RuntimeError):
    """Training cannot proceed or produced an unusable result (NaN loss, no GPU, OOM)."""


def _seed_everything(seed: int) -> None:
    """Seed every RNG and force deterministic cuDNN so a rerun repeats the same training."""
    import torch

    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def _batches(n_items: int, batch_size: int, rng: np.random.Generator) -> Iterator[list[int]]:
    """Yield shuffled index batches; the last one may be smaller."""
    order = rng.permutation(n_items)
    for start in range(0, n_items, batch_size):
        yield [int(i) for i in order[start : start + batch_size]]


def _load_for_training(
    source: str, revision: str | None, n_labels: int, local_only: bool
) -> tuple[Any, Any]:
    """Load model and tokenizer. A fresh classification head is attached to the BERT body."""
    from relayops.ml import configure_environment

    configure_environment()
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    model = AutoModelForSequenceClassification.from_pretrained(
        source, revision=revision, num_labels=n_labels, local_files_only=local_only
    )
    tokenizer = AutoTokenizer.from_pretrained(
        source, revision=revision, local_files_only=local_only
    )
    return model, tokenizer


def _make_optimizer(model: Any, lr: float, total_steps: int) -> tuple[Any, Any]:
    import torch
    from transformers import get_linear_schedule_with_warmup

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr)
    scheduler = get_linear_schedule_with_warmup(  # type: ignore[no-untyped-call]
        optimizer, int(WARMUP_FRACTION * total_steps), total_steps
    )
    return optimizer, scheduler


def _encode_batch(
    tokenizer: Any, texts: Sequence[str], max_length: int, device: str
) -> dict[str, Any]:
    encoded = tokenizer(
        list(texts),
        padding=True,
        truncation=True,
        max_length=max_length,
        return_tensors="pt",
    )
    return {key: value.to(device) for key, value in encoded.items()}


def _train_step(
    model: Any,
    inputs: dict[str, Any],
    labels: Any,
    optimizer: Any,
    scheduler: Any,
    scaler: Any,
    use_amp: bool,
) -> float:
    """One optimiser step with fp16 autocast on CUDA; returns the batch loss."""
    import torch

    optimizer.zero_grad(set_to_none=True)
    with torch.amp.autocast("cuda", dtype=torch.float16, enabled=use_amp):
        loss = model(**inputs, labels=labels).loss
    scaler.scale(loss).backward()
    scaler.step(optimizer)
    scaler.update()
    scheduler.step()
    return float(loss.item())


def _train_epoch(
    model: Any,
    tokenizer: Any,
    texts: Sequence[str],
    labels: Sequence[int],
    optimizer: Any,
    scheduler: Any,
    scaler: Any,
    rng: np.random.Generator,
    settings: "_LoopSettings",
) -> float:
    """Run one pass over the data; returns the mean batch loss."""
    import torch

    model.train()
    losses: list[float] = []
    for indices in _batches(len(texts), settings.batch_size, rng):
        inputs = _encode_batch(
            tokenizer, [texts[i] for i in indices], settings.max_length, settings.device
        )
        targets = torch.tensor([labels[i] for i in indices], device=settings.device)
        loss = _train_step(model, inputs, targets, optimizer, scheduler, scaler, settings.use_amp)
        if not np.isfinite(loss):
            raise TrainingError("NaN loss during fine-tuning; training stopped")
        losses.append(loss)
    return float(np.mean(losses))


class _LoopSettings:
    """Per-run values the epoch loop needs; keeps `_train_epoch` arguments short."""

    def __init__(self, batch_size: int, max_length: int, device: str, use_amp: bool) -> None:
        self.batch_size = batch_size
        self.max_length = max_length
        self.device = device
        self.use_amp = use_amp and device == "cuda"


class FineTunedMiniLM:
    """MiniLM with a classification head, fine-tuned end to end."""

    name = "finetuned_minilm"

    def __init__(
        self,
        model_name: str,
        revision: str,
        seed: int,
        n_labels: int,
        epochs: int = 5,
        batch_size: int = 32,
        lr: float = 5e-5,
        max_length: int = 64,
        device: str = "cuda",
        allow_cpu: bool = False,
        use_amp: bool = False,
        on_epoch_end: Callable[[int, float], None] | None = None,
    ) -> None:
        self.model_name = model_name
        self.revision = revision
        self.seed = seed
        self.n_labels = n_labels
        self.epochs = epochs
        self.batch_size = batch_size
        self.lr = lr
        self.max_length = max_length
        self.device = device
        self.allow_cpu = allow_cpu
        # fp16 is off by default: on the GTX 1650 (no tensor cores) it measured 3x slower
        # per step than fp32 (115 vs 37 ms, batch 32), see .superpowers ledger 2026-11-22.
        self.use_amp = use_amp
        self.on_epoch_end = on_epoch_end
        self._model: Any = None
        self._tokenizer: Any = None

    def _params(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "revision": self.revision,
            "seed": self.seed,
            "n_labels": self.n_labels,
            "epochs": self.epochs,
            "batch_size": self.batch_size,
            "lr": self.lr,
            "max_length": self.max_length,
            "device": self.device,
            "use_amp": self.use_amp,
        }

    def _check_device(self) -> None:
        import torch

        if self.device == "cuda" and not torch.cuda.is_available() and not self.allow_cpu:
            raise TrainingError(
                "CUDA is not available and allow_cpu is False; "
                "fine-tuning on CPU is slow, pass allow_cpu=True to accept that"
            )
        if self.device == "cuda" and not torch.cuda.is_available():
            self.device = "cpu"

    def fit(self, texts: Sequence[str], labels: Sequence[int]) -> None:
        import torch

        self._check_device()
        _seed_everything(self.seed)
        model, tokenizer = _load_for_training(
            self.model_name, self.revision, self.n_labels, local_only=False
        )
        model.to(self.device)
        steps_per_epoch = -(-len(texts) // self.batch_size)
        optimizer, scheduler = _make_optimizer(model, self.lr, steps_per_epoch * self.epochs)
        settings = _LoopSettings(self.batch_size, self.max_length, self.device, self.use_amp)
        scaler = torch.amp.GradScaler("cuda", enabled=settings.use_amp)
        rng = np.random.default_rng(self.seed)
        try:
            for epoch in range(1, self.epochs + 1):
                loss = _train_epoch(
                    model, tokenizer, texts, labels, optimizer, scheduler, scaler, rng, settings
                )
                if self.on_epoch_end is not None:
                    self.on_epoch_end(epoch, loss)
        except torch.cuda.OutOfMemoryError as error:
            raise TrainingError(
                "CUDA out of memory; MiniLM-L6 at batch 32 / length 64 needs well under 1 GB, "
                "so close other GPU programs or lower batch_size"
            ) from error
        self._model, self._tokenizer = model, tokenizer

    def logits(self, texts: Sequence[str]) -> FloatArray:
        import torch

        if self._model is None:
            raise TrainingError("model is not trained or loaded; call fit() or load() first")
        self._model.eval()
        parts: list[FloatArray] = []
        with torch.no_grad():
            for start in range(0, len(texts), self.batch_size):
                chunk = texts[start : start + self.batch_size]
                inputs = _encode_batch(self._tokenizer, chunk, self.max_length, self.device)
                out = self._model(**inputs).logits.float().cpu().numpy()
                parts.append(np.asarray(out, dtype=np.float64))
        if not parts:
            return np.zeros((0, self.n_labels), dtype=np.float64)
        return np.concatenate(parts, axis=0)

    def save(self, directory: Path) -> None:
        if self._model is None:
            raise TrainingError("nothing to save; call fit() or load() first")
        _write_meta(directory, {"kind": self.name, **self._params()})
        self._model.save_pretrained(directory)
        self._tokenizer.save_pretrained(directory)

    @classmethod
    def load(cls, directory: Path) -> Self:
        meta = _read_meta(directory, cls.name)
        params = {k: v for k, v in meta.items() if k != "kind"}
        instance = cls(**params, allow_cpu=True)
        model, tokenizer = _load_for_training(
            str(directory), None, instance.n_labels, local_only=True
        )
        instance._check_device()
        model.to(instance.device)
        instance._model, instance._tokenizer = model, tokenizer
        return instance
