"""Intent classification: datasets, models, calibration, evaluation and inference.

Heavy libraries (torch, transformers, sentence-transformers) are imported inside the
functions that need them, so importing this package stays cheap for the API and tests.
"""

import os

from relayops.core.config import load_ml_settings


def configure_environment() -> None:
    """Point Hugging Face caches outside the repo before any HF library is imported."""
    settings = load_ml_settings()
    os.environ.setdefault("HF_HOME", str(settings.hf_home))
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
