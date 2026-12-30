"""The one boundary between RelayOps and a hosted language model (design §3).

Everything that needs a model takes an `LLMClient`. Two implementations exist:
`OpenAIClient` (real, paid; needs OPENAI_API_KEY and RELAYOPS_LLM_MODEL) and `FakeLLM`
(scripted, for tests and offline runs). Swapping in another provider means adding one
class here; callers don't change.
"""

import contextlib
import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from relayops.core.config import LLMSettings

REQUEST_TIMEOUT_SECONDS = 30.0
MAX_RETRIES = 2


class LLMUnavailable(Exception):
    """No usable model is configured (missing key or model name)."""


class LLMError(Exception):
    """A model call failed or gave no usable JSON object. Never holds prompt or output text."""


class LLMClient(Protocol):
    model_id: str

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> dict[str, Any]:
        """Return a JSON object that follows `schema`; raise LLMError if there is none."""
        ...


@dataclass(frozen=True)
class FakeCall:
    system: str
    user: str
    schema: dict[str, Any]
    max_tokens: int


@dataclass
class FakeLLM:
    """Returns scripted responses in order and records every call."""

    responses: list[dict[str, Any]]
    model_id: str = "fake-llm"
    calls: list[FakeCall] = field(default_factory=list)

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> dict[str, Any]:
        self.calls.append(FakeCall(system, user, schema, max_tokens))
        assert self.responses, "FakeLLM: no scripted response left"
        return self.responses.pop(0)


class OpenAIClient:
    """OpenAI chat completions with strict JSON-schema output. Never logs prompts or keys."""

    def __init__(self, api_key: str | None, model: str | None) -> None:
        if not api_key:
            raise LLMUnavailable("OPENAI_API_KEY is not set")
        if not model:
            raise LLMUnavailable("RELAYOPS_LLM_MODEL is not set")
        self.model_id = model
        self._api_key = api_key
        self._client: Any = None  # created on first use, so construction never hits the network

    def __repr__(self) -> str:
        return f"OpenAIClient(model_id={self.model_id!r})"

    def _openai(self) -> Any:
        if self._client is None:
            import openai

            self._client = openai.OpenAI(
                api_key=self._api_key, timeout=REQUEST_TIMEOUT_SECONDS, max_retries=MAX_RETRIES
            )
        return self._client

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> dict[str, Any]:
        import openai

        failure = ""
        try:
            response = self._openai().chat.completions.create(
                model=self.model_id,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "relayops_output", "schema": schema, "strict": True},
                },
                max_completion_tokens=max_tokens,
            )
        except (openai.OpenAIError, ValueError) as exc:  # ValueError: unencodable or non-JSON body
            failure = type(exc).__name__
        # Raised outside the handler: SDK errors can hold the prompt, so none may be chained.
        if failure:
            raise LLMError(f"model request failed: {failure}")
        return _json_object(response)


def _json_object(response: Any) -> dict[str, Any]:
    """The JSON object in a chat completion, or an LLMError naming what was wrong."""
    choices = getattr(response, "choices", None)  # a non-JSON 200 body arrives as plain text
    if not choices:
        raise LLMError("model returned no choices")
    choice = choices[0]
    if choice.finish_reason != "stop":
        raise LLMError(f"model output incomplete: finish_reason={choice.finish_reason}")
    if choice.message.refusal:
        raise LLMError("model refused the request")
    if not choice.message.content:
        raise LLMError("model returned no content")
    result = None
    with contextlib.suppress(json.JSONDecodeError):  # its `doc` holds the output; don't chain it
        result = json.loads(choice.message.content)
    if not isinstance(result, dict):
        raise LLMError("model output is not a JSON object")
    return result


def llm_from_settings(settings: LLMSettings) -> LLMClient:
    """The configured real client; raises LLMUnavailable when no key/model is set."""
    key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
    return OpenAIClient(api_key=key, model=settings.llm_model)
