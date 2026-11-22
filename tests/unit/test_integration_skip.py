from pathlib import Path

import pytest

from relayops.core.config import Settings
from tests.conftest import integration_skip_reason, unsafe_test_database_reason


@pytest.fixture
def empty_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for name in Settings.model_fields:
        monkeypatch.delenv(f"RELAYOPS_{name.upper()}", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_skip_reason_when_no_env_file(empty_env: Path) -> None:
    reason = integration_skip_reason()

    assert reason is not None
    assert "RELAYOPS_OWNER_DATABASE_URL" in reason


def test_skip_reason_when_test_url_missing(empty_env: Path) -> None:
    (empty_env / ".env").write_text(
        "RELAYOPS_OWNER_DATABASE_URL=postgresql://o:p@h/db\n"
        "RELAYOPS_RELAY_APP_PASSWORD=a\n"
        "RELAYOPS_RELAY_READONLY_PASSWORD=b\n"
        "RELAYOPS_RELAY_TOOLS_PASSWORD=c\n"
        "RELAYOPS_RELAY_APPROVER_PASSWORD=d\n",
        encoding="utf-8",
    )

    reason = integration_skip_reason()

    assert reason is not None
    assert "RELAYOPS_TEST_OWNER_DATABASE_URL" in reason


def test_skip_reason_when_urls_are_empty_as_written_by_setup(empty_env: Path) -> None:
    (empty_env / ".env").write_text(
        "RELAYOPS_OWNER_DATABASE_URL=\n"
        "RELAYOPS_TEST_OWNER_DATABASE_URL=\n"
        "RELAYOPS_RELAY_APP_PASSWORD=a\n"
        "RELAYOPS_RELAY_READONLY_PASSWORD=b\n"
        "RELAYOPS_RELAY_TOOLS_PASSWORD=c\n"
        "RELAYOPS_RELAY_APPROVER_PASSWORD=d\n",
        encoding="utf-8",
    )

    reason = integration_skip_reason()

    assert reason is not None
    assert "RELAYOPS_OWNER_DATABASE_URL" in reason


def test_test_database_must_end_with_test_suffix() -> None:
    reason = unsafe_test_database_reason(
        dev_url="postgresql://o:p@host/relayops", test_url="postgresql://o:p@host/relayops_copy"
    )

    assert reason is not None
    assert "_test" in reason


def test_test_database_must_differ_from_dev() -> None:
    url = "postgresql://o:p@host/relayops_test"

    assert unsafe_test_database_reason(dev_url=url, test_url=url) is not None


def test_distinct_test_database_is_accepted() -> None:
    assert (
        unsafe_test_database_reason(
            dev_url="postgresql://o:p@host/relayops", test_url="postgresql://o:p@host/relayops_test"
        )
        is None
    )
