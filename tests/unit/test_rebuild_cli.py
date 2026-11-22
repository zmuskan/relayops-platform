import pytest

from relayops.data import rebuild
from relayops.db import safety
from tests import conftest as root_conftest


def test_rebuild_dev_requires_yes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_run(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("settings must not be loaded without --yes")

    monkeypatch.setattr(rebuild, "load_settings", must_not_run)

    assert rebuild.main(["--target", "dev"]) == 2
    assert "--yes" in capsys.readouterr().err


def test_safety_guard_importable_from_runtime_package() -> None:
    assert root_conftest.unsafe_test_database_reason is safety.unsafe_test_database_reason
