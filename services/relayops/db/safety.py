"""Guards against running destructive operations on the wrong database.

Safety-critical: lead engineer only (AGENTS.md §5).
"""

from sqlalchemy.engine import make_url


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
