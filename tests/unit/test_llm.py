"""LLM boundary: the fake for tests, and the OpenAI client's safety behaviour (no network)."""

import logging
from pathlib import Path

import pytest

from relayops.core.config import LLMSettings, load_llm_settings
from relayops.core.llm import FakeLLM, LLMUnavailable, OpenAIClient, llm_from_settings

SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in LLMSettings.model_fields:
        monkeypatch.delenv(f"RELAYOPS_{name.upper()}", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_fake_llm_returns_scripted_and_records() -> None:
    llm = FakeLLM([{"answer": "one"}, {"answer": "two"}])

    first = llm.complete_json("sys", "user 1", SCHEMA, max_tokens=50)
    second = llm.complete_json("sys", "user 2", SCHEMA, max_tokens=50)

    assert (first, second) == ({"answer": "one"}, {"answer": "two"})
    assert [c.user for c in llm.calls] == ["user 1", "user 2"]
    assert llm.model_id == "fake-llm"


def test_fake_llm_raises_when_script_exhausted() -> None:
    with pytest.raises(AssertionError, match="no scripted response"):
        FakeLLM([]).complete_json("s", "u", SCHEMA, max_tokens=10)


def test_openai_client_requires_key_and_model() -> None:
    with pytest.raises(LLMUnavailable, match="OPENAI_API_KEY"):
        OpenAIClient(api_key=None, model="some-model")
    with pytest.raises(LLMUnavailable, match="RELAYOPS_LLM_MODEL"):
        OpenAIClient(api_key="sk-x", model=None)


def test_llm_from_settings_without_key_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(LLMUnavailable):
        llm_from_settings(load_llm_settings(str(tmp_path / ".env")))


def test_openai_client_never_logs_key(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    client = OpenAIClient(api_key="sk-secret-value-123", model="some-model")

    assert "sk-secret-value-123" not in caplog.text
    assert "sk-secret-value-123" not in repr(client)


def test_llm_settings_need_no_db_secrets(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("RELAYOPS_OWNER_DATABASE_URL=\nRELAYOPS_LLM_MODEL=m1\n", encoding="utf-8")

    settings = load_llm_settings(str(env))

    assert settings.llm_model == "m1"
    assert settings.openai_api_key is None
