"""Adversarial Phase 2 probes (no DB): rebuild guard aliases and label-name trust."""

import json

import pytest

from relayops.data.banking77 import fetch_label_names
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


def test_attack_label_names_not_validated() -> None:
    """Labels come from an unpinned endpoint with no hash or length check (expect 77)."""
    body = json.dumps({"dataset_info": {"default": {"features": {"label": {"names": ["x"]}}}}})
    with pytest.raises(ValueError):
        fetch_label_names(lambda _url: body.encode())
