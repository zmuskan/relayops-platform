from typing import Any, NoReturn

import pytest
from sqlalchemy.exc import OperationalError

from relayops.core.config import ConfigError
from relayops.db import check
from relayops.db import engine as engine_module
from relayops.db.engine import DatabaseUnavailable, create_engine_for, ping


def test_create_engine_passes_pre_ping_and_connect_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def recorder(*args: Any, **kwargs: Any) -> str:
        calls.append((args, kwargs))
        return "engine"

    monkeypatch.setattr(engine_module, "create_engine", recorder)

    create_engine_for("postgresql+psycopg://u:p@h/db")

    assert calls[0][1]["pool_pre_ping"] is True
    assert calls[0][1]["connect_args"] == {"connect_timeout": 10}


def test_ping_wraps_operational_error() -> None:
    class FakeEngine:
        def connect(self) -> NoReturn:
            raise OperationalError("SELECT 1", {}, Exception("boom"))

    with pytest.raises(DatabaseUnavailable):
        ping(FakeEngine())  # type: ignore[arg-type]


def test_check_main_returns_1_without_config(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom() -> NoReturn:
        raise ConfigError("missing")

    monkeypatch.setattr(check, "load_settings", boom)

    assert check.main() == 1
    out = capsys.readouterr()
    assert "postgresql://" not in out.out + out.err
