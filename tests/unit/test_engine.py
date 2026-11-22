from typing import Any, NoReturn

import psycopg
import pytest
from pydantic import SecretStr
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from relayops.core.config import ConfigError
from relayops.db import check
from relayops.db import engine as engine_module
from relayops.db.engine import DatabaseUnavailable, create_engine_for, libpq_url, ping, psycopg_url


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


def test_psycopg_url_sets_driver() -> None:
    url = make_url(psycopg_url("postgresql://u:p%40s%25@h/db"))

    assert url.drivername == "postgresql+psycopg"
    assert url.password == "p@s%"


def test_libpq_url_strips_driver() -> None:
    url = make_url(libpq_url("postgresql+psycopg://u:p%40s%25@h/db"))

    assert url.drivername == "postgresql"
    assert url.password == "p@s%"


def test_check_main_reports_unavailable_on_operational_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(_url: str) -> NoReturn:
        raise psycopg.OperationalError("host secret.example")

    monkeypatch.setattr(check, "create_engine_for", boom)
    monkeypatch.setattr(check, "load_settings", _fake_settings)

    assert check.main() == 1
    out = capsys.readouterr()
    assert "database unavailable" in out.out
    assert "secret.example" not in out.out + out.err


def _fake_settings() -> Any:
    class Settings:
        test_owner_database_url = None
        owner_database_url = SecretStr("postgresql://u:p@h/db")

    return Settings()
