"""Adversarial QA, Phase 4: secrets and prompt text escaping through exceptions."""

import os
import traceback
from collections.abc import Callable

import httpx2
import openai
import pytest

from relayops.core import config
from relayops.core.llm import LLMError, OpenAIClient

CANARY = "CANARY-7f3a"


def _client(handler: Callable[[httpx2.Request], httpx2.Response]) -> OpenAIClient:
    """Real SDK over an in-memory transport: nothing reaches the network."""
    client = OpenAIClient(api_key="sk-x", model="m")
    client._client = openai.OpenAI(
        api_key="sk-x",
        max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
    )
    return client


def _fail(client: OpenAIClient, user: str) -> BaseException:
    try:
        client.complete_json("s", user, {}, max_tokens=5)
    except BaseException as exc:  # the test inspects whatever escapes
        return exc
    pytest.fail("expected an exception")


def test_attack_llm_error_traceback_hides_the_prompt() -> None:
    client = _client(lambda _: httpx2.Response(400, json={"error": {"message": f"bad: {CANARY}"}}))

    exc = _fail(client, CANARY)

    assert CANARY not in "".join(traceback.format_exception(exc))


def test_attack_llm_error_drops_the_model_output() -> None:
    body = {
        "id": "x",
        "object": "chat.completion",
        "created": 0,
        "model": "m",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": f'{{"a": "{CANARY}'},
            }
        ],
    }
    exc = _fail(_client(lambda _: httpx2.Response(200, json=body)), "u")

    assert isinstance(exc, LLMError)
    assert CANARY not in getattr(exc.__context__, "doc", "")


def test_attack_lone_surrogate_in_prompt_is_a_typed_error() -> None:
    exc = _fail(_client(lambda _: httpx2.Response(500)), f"{CANARY} \ud800")

    assert isinstance(exc, LLMError), type(exc).__name__
    assert CANARY not in str(getattr(exc, "object", ""))


@pytest.mark.parametrize("content_type", ["application/json", "text/plain"])
def test_attack_garbage_http_200_is_a_typed_error(content_type: str) -> None:
    client = _client(
        lambda _: httpx2.Response(200, text=CANARY, headers={"content-type": content_type})
    )

    exc = _fail(client, "u")

    assert isinstance(exc, LLMError), type(exc).__name__


def test_attack_config_error_traceback_hides_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in [k for k in os.environ if k.startswith("RELAYOPS_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("RELAYOPS_OWNER_DATABASE_URL", f"postgresql://o:{CANARY}@h/db")

    with pytest.raises(config.ConfigError) as caught:
        config.load_settings(env_file=None)

    shown = "".join(traceback.format_exception(caught.value))
    assert CANARY not in shown, "a required setting missing prints the other secrets"
