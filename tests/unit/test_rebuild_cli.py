from typing import cast

import pytest
from alembic.util import CommandError

from relayops.core.config import Settings
from relayops.data import rebuild
from relayops.db import migrate, safety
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


def test_rebuild_alembic_failure_returns_1_with_hint(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def failing_rebuild(*_args: object, **_kwargs: object) -> None:
        raise CommandError("upgrade failed")

    monkeypatch.setattr(rebuild, "load_settings", lambda: object())
    monkeypatch.setattr(rebuild, "rebuild", failing_rebuild)

    assert rebuild.main(["--target", "test"]) == 1
    err = capsys.readouterr().err
    assert "intermediate revision" in err
    assert "test" in err


def test_rebuild_discards_escalations_before_going_back(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    for name in ("discard_escalations", "downgrade", "upgrade"):
        monkeypatch.setattr(migrate, name, lambda *_, step=name: order.append(step))
    monkeypatch.setattr(rebuild, "owner_url_for", lambda *_: "postgresql://u:p@localhost/dev")
    monkeypatch.setattr(rebuild, "passwords_from", lambda _: {})
    monkeypatch.setattr(rebuild, "ensure_roles", lambda *_: None)
    monkeypatch.setattr(rebuild, "load_dataset", lambda *_: {})
    monkeypatch.setattr(rebuild, "db_checksum", lambda _: "")

    rebuild.rebuild(cast(Settings, None), "dev")

    assert order == ["discard_escalations", "downgrade", "upgrade"]
