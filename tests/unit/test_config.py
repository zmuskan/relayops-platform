from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from relayops.core.config import (
    ConfigError,
    MLSettings,
    Settings,
    load_ml_settings,
    load_settings,
    role_url,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

FULL_ENV = """\
RELAYOPS_OWNER_DATABASE_URL=postgresql://own:pw@ep-x.neon.tech/relayops?sslmode=require
RELAYOPS_RELAY_APP_PASSWORD=s3cret
RELAYOPS_RELAY_READONLY_PASSWORD=ro
RELAYOPS_RELAY_TOOLS_PASSWORD=tools
RELAYOPS_RELAY_APPROVER_PASSWORD=appr
"""


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # Clear every RELAYOPS_* setting (DB and ML paths) so the machine's env can't leak in.
    for name in {*Settings.model_fields, *MLSettings.model_fields}:
        monkeypatch.delenv(f"RELAYOPS_{name.upper()}", raising=False)


def _write_env(tmp_path: Path, text: str = FULL_ENV) -> str:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_missing_owner_url_raises_config_error_naming_key(tmp_path: Path) -> None:
    env_file = _write_env(tmp_path, "RELAYOPS_RELAY_APP_PASSWORD=x\n")

    with pytest.raises(ConfigError) as exc:
        load_settings(env_file)

    assert "RELAYOPS_OWNER_DATABASE_URL" in str(exc.value)


def test_load_settings_reads_values_from_env_file(tmp_path: Path) -> None:
    settings = load_settings(_write_env(tmp_path))

    assert settings.relay_app_password.get_secret_value() == "s3cret"
    assert settings.log_level == "INFO"


def test_role_url_swaps_credentials_keeps_host_and_db() -> None:
    base = "postgresql://own:pw@ep-x.neon.tech/relayops?sslmode=require"

    url = make_url(role_url(base, "relay_app", "s3cret"))

    assert url.drivername == "postgresql+psycopg"
    assert url.username == "relay_app"
    assert url.password == "s3cret"
    assert url.host == "ep-x.neon.tech"
    assert url.database == "relayops"
    assert dict(url.query) == {"sslmode": "require"}


def test_role_url_escapes_special_characters_in_password() -> None:
    base = "postgresql://own:pw@ep-x.neon.tech/relayops"

    url = make_url(role_url(base, "relay_app", "p@ss:w/rd%"))

    assert url.password == "p@ss:w/rd%"
    assert url.host == "ep-x.neon.tech"


def test_settings_repr_hides_secrets(tmp_path: Path) -> None:
    settings = load_settings(_write_env(tmp_path))

    assert "s3cret" not in repr(settings)


def test_env_example_lists_every_settings_field() -> None:
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")

    for name in Settings.model_fields:
        assert f"RELAYOPS_{name.upper()}=" in text


def test_ml_settings_need_no_db_secrets(tmp_path: Path) -> None:
    env_file = _write_env(tmp_path, "RELAYOPS_OWNER_DATABASE_URL=\n")

    settings = load_ml_settings(env_file)

    assert settings.models_dir == Path.home() / ".relayops" / "models"


def test_ml_paths_default_under_home(tmp_path: Path) -> None:
    s = load_ml_settings(_write_env(tmp_path, ""))
    home = Path.home() / ".relayops"

    assert s.hf_home == home / "hf"
    assert s.mlflow_artifacts_dir == home / "mlartifacts"
    assert s.mlflow_tracking_uri == f"sqlite:///{(home / 'mlflow.db').as_posix()}"
    assert s.intent_model_dir is None
