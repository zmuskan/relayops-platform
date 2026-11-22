"""Skip integration tests cleanly when no Neon test database is configured.

A fresh clone has no .env; `python tasks.py check` must still pass there, with the
integration tests reported as skipped (never a collection crash).
"""

import pytest
from sqlalchemy.engine import make_url

from relayops.core.config import ConfigError, load_settings


def integration_skip_reason() -> str | None:
    """Why integration tests can't run here, or None if they can."""
    try:
        settings = load_settings()
    except ConfigError as exc:
        return f"no usable .env: {exc}"
    if settings.test_owner_database_url is None:
        return "RELAYOPS_TEST_OWNER_DATABASE_URL is not set"
    return None


def unsafe_test_database_reason(dev_url: str, test_url: str) -> str | None:
    """Why the configured test database must not be rebuilt, or None if it is safe.

    The integration suite drops and recreates every table in the test database, and
    DROP TABLE is not stopped by the audit trigger. A copy-paste of the dev URL into
    the test key would destroy the dev audit trail, so refuse unless the target is
    clearly a separate *_test database.
    """
    dev, test = make_url(dev_url), make_url(test_url)
    if not (test.database or "").endswith("_test"):
        return f"test database name must end with '_test' (got {test.database!r})"
    if (dev.host, dev.database) == (test.host, test.database):
        return "test database URL points at the dev database"
    return None


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    reason = integration_skip_reason()
    if reason is None:
        return
    skip = pytest.mark.skip(reason=reason)
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)
