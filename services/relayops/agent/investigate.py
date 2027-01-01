"""The one stage where a model chooses tools: read-only, and at most six calls."""

import json

import anyio.to_thread

from relayops.agent.allow_list import INVESTIGATE
from relayops.agent.prompts import INVESTIGATION_PROMPT
from relayops.agent.state import Evidence
from relayops.agent.tool_gateway import ToolGateway
from relayops.core.fences import neutralise_fences
from relayops.core.json_safe import json_safe
from relayops.core.llm import LLMClient, LLMOutputError, ToolCall, ToolExchange, ToolSpec

MAX_TOOL_CALLS = 6
MAX_RESULT_CHARS = 8000
MAX_TOKENS = 1000
MAX_UNUSABLE_TURNS = 2


def _as_output(evidence: Evidence) -> str:
    body = {"error": evidence.error} if evidence.result is None else evidence.result
    text = neutralise_fences(json.dumps(body, ensure_ascii=False))[:MAX_RESULT_CHARS]
    return f"<<<TOOL RESULT>>>\n{text}\n<<<END TOOL RESULT>>>"


async def investigate(llm: LLMClient, gateway: ToolGateway, request: str) -> list[Evidence]:
    """Let the model look things up until it stops or the cap is reached.

    Refused and failed calls count too. Everything goes through the gateway, which scopes,
    limits and records each call; a call the model may not make comes back as an error.
    After repeated unusable answers the rules judge what was found until then.
    """
    tools = [ToolSpec(t.name, t.description, t.input_schema) for t in await gateway.model_tools()]
    system = INVESTIGATION_PROMPT.format(cap=MAX_TOOL_CALLS)
    evidence: list[Evidence] = []
    exchanges: list[ToolExchange] = []

    def ask() -> list[ToolCall]:
        return llm.choose_tools(system, request, tools, exchanges, max_tokens=MAX_TOKENS).calls

    unusable = 0
    while len(evidence) < MAX_TOOL_CALLS and unusable < MAX_UNUSABLE_TURNS:
        try:
            calls = await anyio.to_thread.run_sync(ask)
        except LLMOutputError:
            unusable += 1
            continue
        if not calls:
            break
        for call in calls[: MAX_TOOL_CALLS - len(evidence)]:
            outcome = await gateway.call(INVESTIGATE, call.name, call.arguments)
            item = Evidence(
                tool=json_safe(call.name),
                result=outcome.result,
                error=outcome.error,
            )
            evidence.append(item)
            exchanges.append(ToolExchange(call, _as_output(item)))
    return evidence
