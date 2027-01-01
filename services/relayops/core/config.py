"""The one Settings object. Values come from RELAYOPS_* env vars or a .env file."""

from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

ENV_PREFIX = "RELAYOPS_"
RELAYOPS_HOME = Path.home() / ".relayops"  # heavy files live here, outside OneDrive
DEFAULT_DATA_DIR = RELAYOPS_HOME / "data"


class ConfigError(Exception):
    """Settings are missing or invalid."""


class Settings(BaseSettings):
    """Secrets are SecretStr so they never show up in repr or logs."""

    # env_ignore_empty: `KEY=` lines written by `tasks.py setup` count as missing, not "".
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore", env_ignore_empty=True)

    owner_database_url: SecretStr
    test_owner_database_url: SecretStr | None = None
    relay_app_password: SecretStr
    relay_readonly_password: SecretStr
    relay_tools_password: SecretStr
    relay_approver_password: SecretStr
    log_level: str = "INFO"
    data_dir: Path = DEFAULT_DATA_DIR
    # Policy rules read this instead of the real time: the fixture data ends on a fixed day.
    demo_now: AwareDatetime | None = None


class DataSettings(BaseSettings):
    """Only what dataset download needs, so it works without any database URL."""

    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore", env_ignore_empty=True)

    data_dir: Path = DEFAULT_DATA_DIR


def load_data_settings(env_file: str | None = ".env") -> DataSettings:
    return DataSettings(_env_file=env_file)


class MLSettings(DataSettings):
    """Paths for training and serving models; like DataSettings, needs no DB secrets."""

    models_dir: Path = RELAYOPS_HOME / "models"
    hf_home: Path = RELAYOPS_HOME / "hf"
    mlflow_tracking_uri: str = f"sqlite:///{(RELAYOPS_HOME / 'mlflow.db').as_posix()}"
    mlflow_artifacts_dir: Path = RELAYOPS_HOME / "mlartifacts"
    intent_model_dir: Path | None = None  # overrides models_dir/intent/selected.json


class LLMSettings(BaseSettings):
    """Hosted-model settings; like DataSettings, needs no DB secrets. Key is optional."""

    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, extra="ignore", env_ignore_empty=True)

    # Read without the RELAYOPS_ prefix: OPENAI_API_KEY is the variable everyone expects.
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    llm_model: str | None = None  # RELAYOPS_LLM_MODEL, chosen from the key's model list
    llm_provider: Literal["openai", "offline"] = "openai"  # offline: fixed rules, no model
    llm_temperature: float | None = None  # sent only if set: some models reject it
    # Prices in USD per million tokens. Without both, a run's cost is recorded as unknown.
    llm_input_usd_per_million: float | None = Field(default=None, ge=0)
    llm_output_usd_per_million: float | None = Field(default=None, ge=0)


def load_llm_settings(env_file: str | None = ".env") -> LLMSettings:
    return LLMSettings(_env_file=env_file)


def load_ml_settings(env_file: str | None = ".env") -> MLSettings:
    return MLSettings(_env_file=env_file)


def load_settings(env_file: str | None = ".env") -> Settings:
    """Build Settings, turning pydantic errors into a ConfigError naming the env keys."""
    try:
        return Settings(_env_file=env_file)
    except ValidationError as exc:
        keys = [f"{ENV_PREFIX}{str(err['loc'][0]).upper()}" for err in exc.errors()]
    # Raised outside the handler: a chained pydantic error would print the other settings' values.
    raise ConfigError(f"Invalid or missing settings: {', '.join(keys)}")


def role_url(base_url: str, role: str, password: str) -> str:
    """Rebuild the owner URL for another DB role; keeps host, database and query."""
    url = make_url(base_url).set(drivername="postgresql+psycopg", username=role, password=password)
    return url.render_as_string(hide_password=False)
