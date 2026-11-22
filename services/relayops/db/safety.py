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
    test_db = _effective_database(test_url)
    if not test_db.endswith("_test"):
        return f"test database name must end with '_test' (got {test_db!r})"
    if (_canonical_host(dev.host), _effective_database(dev_url)) == (
        _canonical_host(test.host),
        test_db,
    ):
        return "test database URL points at the dev database"
    return None


def _canonical_host(host: str | None) -> str:
    """Neon serves the same database on `<endpoint>` and `<endpoint>-pooler`; hosts are
    case-insensitive and may carry a trailing dot. Compare them in one canonical form."""
    return (host or "").lower().rstrip(".").replace("-pooler.", ".")


def _effective_database(url: str) -> str:
    """libpq lets `?dbname=` override the path database; honour it like libpq does."""
    parsed = make_url(url)
    override = parsed.query.get("dbname")
    if isinstance(override, tuple):
        override = override[-1]
    return (override or parsed.database or "").lower()
