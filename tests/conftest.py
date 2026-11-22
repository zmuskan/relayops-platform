"""Skip integration tests cleanly when no Neon test database is configured.

A fresh clone has no .env; `python tasks.py check` must still pass there, with the
integration tests reported as skipped (never a collection crash).
"""

import pytest

from relayops.core.config import ConfigError, load_settings
from relayops.db.safety import unsafe_test_database_reason

__all__ = ["integration_skip_reason", "unsafe_test_database_reason"]


def integration_skip_reason() -> str | None:
    """Why integration tests can't run here, or None if they can."""
    try:
        settings = load_settings()
    except ConfigError as exc:
        return f"no usable .env: {exc}"
    if settings.test_owner_database_url is None:
        return "RELAYOPS_TEST_OWNER_DATABASE_URL is not set"
    return None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    reason = integration_skip_reason()
    if reason is None:
        return
    skip = pytest.mark.skip(reason=reason)
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)
