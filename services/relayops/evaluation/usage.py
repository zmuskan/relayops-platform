"""How large the prompts of a real run would be. An estimate: no model is called."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from relayops.core.llm import JsonReply, LLMClient, ToolExchange, ToolSpec, ToolTurn

CHARS_PER_TOKEN = 4  # the usual rule of thumb for English text
ASSUMED_OUTPUT_TOKENS = 150  # for each answer; the schemas allow little more


@dataclass
class PromptSizes:
    """Passes every call on and adds up what was sent."""

    llm: LLMClient
    turns: int = 0
    chars: int = 0
    by_turn: dict[str, list[int]] = field(default_factory=dict)

    @property
    def model_id(self) -> str:
        return self.llm.model_id

    def _add(self, kind: str, *parts: str) -> None:
        size = sum(len(p) for p in parts)
        self.turns += 1
        self.chars += size
        self.by_turn.setdefault(kind, []).append(size)

    def complete_json(
        self, system: str, user: str, schema: dict[str, Any], *, max_tokens: int
    ) -> JsonReply:
        kind = "respond" if "explanation" in schema["properties"] else "understand"
        self._add(kind, system, user, json.dumps(schema))
        return self.llm.complete_json(system, user, schema, max_tokens=max_tokens)

    def choose_tools(
        self,
        system: str,
        user: str,
        tools: Sequence[ToolSpec],
        exchanges: Sequence[ToolExchange],
        *,
        max_tokens: int,
    ) -> ToolTurn:
        offered = [t.name + t.description + json.dumps(t.input_schema) for t in tools]
        seen = [json.dumps(e.call.arguments) + e.output for e in exchanges]
        self._add("investigate", system, user, *offered, *seen)
        return self.llm.choose_tools(system, user, tools, exchanges, max_tokens=max_tokens)

    def estimate(self, attempts: int) -> dict[str, Any]:
        """Tokens for one attempt, on average."""
        return {
            "assumptions": {
                "chars_per_token": CHARS_PER_TOKEN,
                "output_tokens_per_turn": ASSUMED_OUTPUT_TOKENS,
                "turns": "as many as the offline model makes; a real model may make more",
            },
            "turns_per_attempt": round(self.turns / attempts, 2),
            "input_tokens_per_attempt": round(self.chars / CHARS_PER_TOKEN / attempts),
            "output_tokens_per_attempt": round(self.turns * ASSUMED_OUTPUT_TOKENS / attempts),
            "mean_input_tokens_by_turn": {
                kind: round(sum(sizes) / len(sizes) / CHARS_PER_TOKEN)
                for kind, sizes in sorted(self.by_turn.items())
            },
        }
