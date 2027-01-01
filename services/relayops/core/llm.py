"""The one boundary between RelayOps and a hosted language model (design §3).

Everything that needs a model takes an `LLMClient`. Two implementations exist:
`OpenAIClient` (real, paid; needs OPENAI_API_KEY and RELAYOPS_LLM_MODEL) and `FakeLLM`
(scripted, for tests and offline runs). Swapping in another provider means adding one
class here; callers don't change.
"""

import contextlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from relayops.core.config import LLMSettings

REQUEST_TIMEOUT_SECONDS = 30.0
MAX_RETRIES = 2


class LLMUnavailable(Exception):
    """No usable model is configured (missing key or model name)."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


class LLMError(Exception):
    """A model call failed. Never holds prompt or output text.

    `usage` is what the call still cost: an unusable answer is billed too.
    """

    def __init__(self, message: str, usage: Usage | None = None) -> None:
        super().__init__(message)
        self.usage = usage or Usage()


class LLMOutputError(LLMError):
    """The model answered, but not usably. Asking again can help; after an outage it cannot."""


@dataclass(frozen=True)
class JsonReply:
    data: dict[str, Any]
    usage: Usage = Usage()


@dataclass(frozen=True)
class ToolSpec:
    """A tool as offered to the model."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    """A tool the model wants called. Untrusted: both name and arguments are its own words."""

    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolExchange:
    """One finished call, as the model sees it on its next turn."""

    call: ToolCall
    output: str


@dataclass(frozen=True)
class ToolTurn:
    """The calls the model asks for now. None means it has finished."""

    calls: list[ToolCall]
    usage: Usage = Usage()


class LLMClient(Protocol):
    @property
    def model_id(self) -> str: ...

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> JsonReply:
        """Return a JSON object that follows `schema`; raise LLMOutputError if there is none."""
        ...

    def choose_tools(
        self,
        system: str,
        user: str,
        tools: Sequence[ToolSpec],
        exchanges: Sequence[ToolExchange],
        *,
        max_tokens: int,
    ) -> ToolTurn:
        """Return the next tool calls, given the calls made so far and their results."""
        ...


@dataclass(frozen=True)
class FakeCall:
    """`schema` is empty for a tool turn; `exchanges` is empty for a JSON completion."""

    system: str
    user: str
    schema: dict[str, Any]
    max_tokens: int
    exchanges: tuple[ToolExchange, ...] = ()


@dataclass
class FakeLLM:
    """Returns scripted responses in order and records every call.

    A dict answers `complete_json`, a list of calls answers `choose_tools`, an error is raised.
    """

    responses: list[dict[str, Any] | list[ToolCall] | LLMError]
    model_id: str = "fake-llm"
    usage: Usage = Usage()
    calls: list[FakeCall] = field(default_factory=list)

    def _next(self, call: FakeCall) -> dict[str, Any] | list[ToolCall]:
        self.calls.append(call)
        assert self.responses, "FakeLLM: no scripted response left"
        response = self.responses.pop(0)
        if isinstance(response, LLMError):
            raise response
        return response

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> JsonReply:
        response = self._next(FakeCall(system, user, schema, max_tokens))
        assert isinstance(response, dict), "FakeLLM: expected a scripted JSON object"
        return JsonReply(response, self.usage)

    def choose_tools(
        self,
        system: str,
        user: str,
        tools: Sequence[ToolSpec],
        exchanges: Sequence[ToolExchange],
        *,
        max_tokens: int,
    ) -> ToolTurn:
        response = self._next(FakeCall(system, user, {}, max_tokens, tuple(exchanges)))
        assert isinstance(response, list), "FakeLLM: expected scripted tool calls"
        return ToolTurn(response, self.usage)


class OpenAIClient:
    """OpenAI chat completions: strict JSON-schema output and tools. Never logs prompts or keys."""

    def __init__(
        self,
        api_key: str | None,
        model: str | None,
        temperature: float | None = None,
        *,
        base_url: str | None = None,
        timeout_seconds: float = REQUEST_TIMEOUT_SECONDS,
        max_retries: int = MAX_RETRIES,
    ) -> None:
        if not api_key:
            raise LLMUnavailable("OPENAI_API_KEY is not set")
        if not model:
            raise LLMUnavailable("RELAYOPS_LLM_MODEL is not set")
        self.model_id = model
        self._api_key = api_key
        self._options = {} if temperature is None else {"temperature": temperature}
        self._connection: dict[str, Any] = {
            "base_url": base_url,  # None: the SDK's own
            "timeout": timeout_seconds,
            "max_retries": max_retries,
        }
        self._client: Any = None  # created on first use, so construction never hits the network

    def __repr__(self) -> str:
        return f"OpenAIClient(model_id={self.model_id!r})"

    def _openai(self) -> Any:
        if self._client is None:
            import openai

            self._client = openai.OpenAI(api_key=self._api_key, **self._connection)
        return self._client

    def _create(self, **request: Any) -> Any:
        import openai

        failure = ""
        try:
            return self._openai().chat.completions.create(
                model=self.model_id, **self._options, **request
            )
        except (openai.OpenAIError, ValueError) as exc:  # ValueError: unencodable or non-JSON body
            failure = type(exc).__name__
        # Raised outside the handler: SDK errors can hold the prompt, so none may be chained.
        raise LLMError(f"model request failed: {failure}")

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> JsonReply:
        response = self._create(
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "relayops_output", "schema": schema, "strict": True},
            },
            max_completion_tokens=max_tokens,
        )
        usage = _usage(response)
        message = _message(response, "stop", usage)
        if not message.content:
            raise LLMOutputError("model returned no content", usage)
        return JsonReply(_json_object(message.content, usage), usage)

    def choose_tools(
        self,
        system: str,
        user: str,
        tools: Sequence[ToolSpec],
        exchanges: Sequence[ToolExchange],
        *,
        max_tokens: int,
    ) -> ToolTurn:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        for exchange in exchanges:
            messages += _as_messages(exchange)
        response = self._create(
            messages=messages,
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.input_schema,
                    },
                }
                for tool in tools
            ],
            max_completion_tokens=max_tokens,
        )
        usage = _usage(response)
        choices = getattr(response, "choices", None)
        finished = "stop"  # without tool calls, the model is done
        if choices and choices[0].finish_reason == "tool_calls":
            finished = "tool_calls"
        message = _message(response, finished, usage)
        return ToolTurn(
            [
                ToolCall(c.id, c.function.name, _json_object(c.function.arguments or "{}", usage))
                for c in message.tool_calls or []
                if c.type == "function"
            ],
            usage,
        )


def _as_messages(exchange: ToolExchange) -> list[dict[str, Any]]:
    call = exchange.call
    return [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": call.call_id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                }
            ],
        },
        {"role": "tool", "tool_call_id": call.call_id, "content": exchange.output},
    ]


def _usage(response: Any) -> Usage:
    reported = getattr(response, "usage", None)
    if reported is None:
        return Usage()
    return Usage(reported.prompt_tokens, reported.completion_tokens)


def _message(response: Any, finish_reason: str, usage: Usage) -> Any:
    """The message of a complete answer, or an LLMOutputError naming what was wrong."""
    choices = getattr(response, "choices", None)  # a non-JSON 200 body arrives as plain text
    if not choices:
        raise LLMOutputError("model returned no choices", usage)
    choice = choices[0]
    if choice.finish_reason != finish_reason:
        raise LLMOutputError(
            f"model output incomplete: finish_reason={choice.finish_reason}", usage
        )
    if choice.message.refusal:
        raise LLMOutputError("model refused the request", usage)
    return choice.message


def _json_object(text: str, usage: Usage) -> dict[str, Any]:
    result = None
    with contextlib.suppress(json.JSONDecodeError):  # its `doc` holds the output; don't chain it
        result = json.loads(text)
    if not isinstance(result, dict):
        raise LLMOutputError("model output is not a JSON object", usage)
    return result


def llm_from_settings(settings: LLMSettings) -> LLMClient:
    """The configured real client; raises LLMUnavailable when no key/model is set."""
    key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
    return OpenAIClient(api_key=key, model=settings.llm_model, temperature=settings.llm_temperature)
