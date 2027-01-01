"""Counts tokens and cost of every model call, failed ones included."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from relayops.core.config import LLMSettings
from relayops.core.llm import (
    JsonReply,
    LLMClient,
    LLMError,
    ToolExchange,
    ToolSpec,
    ToolTurn,
    Usage,
)


@dataclass(frozen=True)
class Prices:
    """USD per million tokens, which is the same number as micro-USD per token."""

    input: float
    output: float

    def cost_usd_micros(self, usage: Usage) -> int:
        return round(usage.input_tokens * self.input + usage.output_tokens * self.output)


def prices_from(settings: LLMSettings) -> Prices | None:
    """None unless both are configured. A missing price must not look like a free model."""
    given = settings.llm_input_usd_per_million, settings.llm_output_usd_per_million
    return None if given[0] is None or given[1] is None else Prices(given[0], given[1])


class MeteredLLM:
    """An LLMClient that reports the usage of each call to `record`."""

    def __init__(self, llm: LLMClient, record: Callable[[Usage], None]) -> None:
        self._llm = llm
        self._record = record

    @property
    def model_id(self) -> str:
        return self._llm.model_id

    def _metered[Reply: (JsonReply, ToolTurn)](self, call: Callable[[], Reply]) -> Reply:
        try:
            reply = call()
        except LLMError as exc:
            self._record(exc.usage)
            raise
        self._record(reply.usage)
        return reply

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> JsonReply:
        return self._metered(
            lambda: self._llm.complete_json(system, user, schema, max_tokens=max_tokens)
        )

    def choose_tools(
        self,
        system: str,
        user: str,
        tools: Sequence[ToolSpec],
        exchanges: Sequence[ToolExchange],
        *,
        max_tokens: int,
    ) -> ToolTurn:
        return self._metered(
            lambda: self._llm.choose_tools(system, user, tools, exchanges, max_tokens=max_tokens)
        )
