"""Adversarial Phase 2 probes (no DB): rebuild guard aliases and label-name trust."""

from relayops.db.safety import unsafe_test_database_reason

DEV = "postgresql://o:p@ep-abc.region.neon.tech/relayops_test"


def test_attack_guard_ignores_host_case() -> None:
    """Hostnames are case-insensitive; same database via different casing must be refused."""
    test = "postgresql://o:p@EP-ABC.region.neon.tech/relayops_test"
    assert unsafe_test_database_reason(DEV, test) is not None


def test_attack_guard_ignores_neon_pooler_alias() -> None:
    """The -pooler host reaches the same database as the direct host."""
    test = "postgresql://o:p@ep-abc-pooler.region.neon.tech/relayops_test"
    assert unsafe_test_database_reason(DEV, test) is not None


def test_attack_guard_ignores_trailing_dot_host() -> None:
    test = "postgresql://o:p@ep-abc.region.neon.tech./relayops_test"
    assert unsafe_test_database_reason(DEV, test) is not None
