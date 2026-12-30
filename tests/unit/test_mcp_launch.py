"""The server process must receive the relay_tools credential and no other."""

import subprocess
import sys

import pytest
from pydantic import SecretStr

from relayops.core.config import Settings
from relayops.mcp_server.launch import server_parameters


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        owner_database_url=SecretStr("postgresql://owner:owner-secret@db.example/relayops"),
        relay_app_password=SecretStr("app-secret"),
        relay_readonly_password=SecretStr("readonly-secret"),
        relay_tools_password=SecretStr("tools-secret"),
        relay_approver_password=SecretStr("approver-secret"),
    )


def test_child_gets_only_the_tools_credential(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")

    env = server_parameters(settings, "/hf").env or {}

    assert env["RELAYOPS_TOOLS_DATABASE_URL"] == (
        "postgresql+psycopg://relay_tools:tools-secret@db.example/relayops"
    )
    text = " ".join(env.values())
    for secret in ("owner-secret", "app-secret", "readonly-secret", "approver-secret", "sk-"):
        assert secret not in text


def test_child_never_downloads_models(settings: Settings) -> None:
    assert (server_parameters(settings, "/hf").env or {})["HF_HUB_OFFLINE"] == "1"


def test_server_without_its_url_exits_without_a_traceback() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "relayops.mcp_server"],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert result.stdout == ""
    assert "RELAYOPS_TOOLS_DATABASE_URL is not set" in result.stderr
    assert "Traceback" not in result.stderr
