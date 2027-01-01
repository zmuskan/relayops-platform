"""The fixed-stage graph (docs/architecture/agent-state.md).

A model is asked three things: what the customer says (`understand`), which read-only tools
to call (`investigate`) and a paragraph of explanation (`respond`). Every decision, every
write and every edge is code.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

import anyio.to_thread
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import interrupt
from sqlalchemy import Engine, select, update

from relayops.agent import facts, policies, prompts, reply, rules, runs
from relayops.agent.investigate import investigate as run_investigation
from relayops.agent.state import (
    Approval,
    Decision,
    ExecutionOutcome,
    ExtractedFields,
    RunState,
)
from relayops.agent.tool_gateway import ToolGateway
from relayops.core.calendar import IST
from relayops.core.llm import LLMClient, LLMError, LLMOutputError
from relayops.db.tables import action_proposals, intents, tickets
from relayops.mcp_server.schemas import EscalationReason
from relayops.ml.inference import Prediction
from relayops.rag.generate import Citation
from relayops.rag.retrieve import RetrievalResult

UNDERSTAND_ATTEMPTS = 3
MAX_TOKENS = 1000
MAX_QUERY_CHARS = 500
LOSS_REPORTED = "loss_reported"  # ours, not one of the database's answers
MAX_CLASSIFY_CHARS = 2000
# A refusal with one of these reasons is a past decision by people, not a problem to look into.
CLOSED_PROPOSALS: dict[str, EscalationReason] = {
    "rejected_proposal": "rejected_proposal",
    "expired_proposal": "expired_proposal",
}


class ClassifierUnavailable(Exception):
    """No intent model is loaded."""


class ToolFailure(Exception):
    """A write through the MCP server failed, so the run cannot go on."""


class ExecutionUnconfirmed(Exception):
    """Execute gave no clear answer and the proposal is not executed."""


@dataclass(frozen=True)
class AgentDeps:
    """Everything a run touches. `app` logs in as `relay_app`; `retrieve` as `relay_readonly`."""

    app: Engine
    gateway: ToolGateway
    llm: LLMClient
    classify: Callable[[str], Prediction] | None
    retrieve: Callable[[str], RetrievalResult]
    clock: Callable[[], datetime]


class Node(Protocol):
    async def __call__(self, state: RunState) -> RunState: ...


Graph = CompiledStateGraph[RunState, None, RunState, RunState]


def customer_text(state: RunState) -> str:
    return "\n".join(m.body for m in state["messages"] if m.sender == "customer").strip()


class Nodes:
    """One method per stage. Holds the run's dependencies; all state goes through LangGraph."""

    def __init__(self, deps: AgentDeps) -> None:
        self._deps = deps

    async def understand(self, state: RunState) -> RunState:
        today = self._deps.clock().astimezone(IST).date()
        request = prompts.ticket_text(state["subject"], state["messages"])

        def extract() -> ExtractedFields | None:
            for _ in range(UNDERSTAND_ATTEMPTS):
                try:
                    answer = self._deps.llm.complete_json(
                        prompts.EXTRACTION_PROMPT,
                        request,
                        prompts.EXTRACTION_SCHEMA,
                        max_tokens=MAX_TOKENS,
                    )
                    return prompts.parse_extraction(answer.data, today)
                except (LLMOutputError, prompts.UnusableExtraction):
                    continue  # unusable answer: ask again. An outage (LLMError) ends the run.
            return None

        return {"fields": await anyio.to_thread.run_sync(extract)}

    async def classify(self, state: RunState) -> RunState:
        classifier = self._deps.classify
        if classifier is None:
            raise ClassifierUnavailable("no intent model is loaded")
        text = customer_text(state)[:MAX_CLASSIFY_CHARS] or state["subject"]
        prediction = await anyio.to_thread.run_sync(classifier, text)

        def store() -> None:
            # An uncertain guess is not written as the ticket's intent: others read that column.
            certain = select(intents.c.id).where(intents.c.label == prediction.intent)
            with self._deps.app.begin() as conn:
                conn.execute(
                    update(tickets)
                    .where(tickets.c.id == state["ticket_id"])
                    .values(
                        intent_id=None if prediction.uncertain else certain.scalar_subquery(),
                        intent_confidence=prediction.confidence,
                    )
                )

        await anyio.to_thread.run_sync(store)
        return {
            "intent": prediction.intent,
            "workflow": prediction.workflow,  # type: ignore[typeddict-item]  # a Workflow label
            "intent_confidence": prediction.confidence,
            "uncertain": prediction.uncertain,
        }

    async def clarify(self, state: RunState) -> RunState:
        return {"response": reply.CLARIFY, "response_source": "template", "citations": []}

    async def retrieve(self, state: RunState) -> RunState:
        query = (customer_text(state) or state["subject"])[:MAX_QUERY_CHARS]

        def search() -> RetrievalResult:
            with self._deps.app.connect() as conn:
                policies.check_policies_current(conn)
            return self._deps.retrieve(query)

        found = await anyio.to_thread.run_sync(search)
        return {
            "policy_chunks": found.chunks if found.sufficient else [],
            "policy_sufficient": found.sufficient,
        }

    async def investigate(self, state: RunState) -> RunState:
        fields = state["fields"] or ExtractedFields()
        request = prompts.investigation_request(
            state["subject"],
            state["messages"],
            fields,
            state["opened_at"],
            state["policy_chunks"],
        )
        evidence = await run_investigation(self._deps.llm, self._deps.gateway, request)

        def gather() -> Any:
            with self._deps.app.connect() as conn:
                return facts.gather_facts(conn, state["ticket_id"], fields)

        return {
            "evidence": evidence,
            "tool_calls_used": len(evidence),
            "facts": await anyio.to_thread.run_sync(gather),
        }

    async def validate(self, state: RunState) -> RunState:
        uncertain = state["uncertain"]
        decision = rules.validate(
            rules.Case(
                intent=None if uncertain else state["intent"],
                workflow=None if uncertain else state["workflow"],
                fields=state["fields"] or ExtractedFields(),
                subject=state["subject"],
                messages=state["messages"],
                evidence=state["evidence"],
                facts=state["facts"],
                policy_sufficient=state["policy_sufficient"],
            ),
            self._deps.clock(),
        )
        target = decision.target_transaction_id
        if target is not None:

            def link() -> None:
                with self._deps.app.begin() as conn:
                    facts.link_ticket(conn, state["ticket_id"], target)

            await anyio.to_thread.run_sync(link)
        return {"decision": decision}

    async def propose(self, state: RunState) -> RunState:
        decision = state["decision"]
        arguments: dict[str, Any] = {"action_type": decision.action_type}
        if decision.target_card_id is not None:
            arguments["card_id"] = decision.target_card_id
        else:
            arguments["transaction_id"] = decision.target_transaction_id
        result = await self._write("propose", "propose_refund", arguments)
        if result["status"] == "refused":
            return {"proposal_id": None, "proposal_refusal": result["reason"]}
        proposal_id = int(result["proposal_id"])
        # Another run may have made this proposal, and a person may have decided it already.
        pending = result["status"] == "pending_approval"
        interim = reply.interim_reply(decision, state["facts"]) if pending else None
        await anyio.to_thread.run_sync(
            runs.attach_proposal, self._deps.app, state["run_id"], proposal_id, interim
        )
        return {"proposal_id": proposal_id, "proposal_refusal": None}

    async def _write(self, stage: str, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Both writes are idempotent per run, so a later attempt finds what this one made."""
        outcome = await self._deps.gateway.call(stage, tool, arguments)
        if outcome.result is None:
            raise ToolFailure(f"{tool} failed")
        return outcome.result

    async def wait_for_approval(self, state: RunState) -> RunState:
        """Nothing else may happen here: on resume this runs again from its first line."""
        approval: Approval = interrupt({"proposal_id": state["proposal_id"]})
        return {"approval": approval}

    async def execute(self, state: RunState) -> RunState:
        """The database decides whether the approval is good. This only asks.

        A card is not unblocked if the customer reported it lost after the proposal was made.
        """
        proposal_id = state["proposal_id"]

        def stored_status() -> str | None:
            with self._deps.app.connect() as conn:
                return conn.execute(
                    select(action_proposals.c.status).where(action_proposals.c.id == proposal_id)
                ).scalar_one_or_none()

        def unsafe_now() -> bool:
            with self._deps.app.connect() as conn:
                return facts.loss_reported_since(conn, state["ticket_id"], state["intent"])

        if (
            state["decision"].action_type == "card_unblock"
            and await anyio.to_thread.run_sync(stored_status) == "approved"
            and await anyio.to_thread.run_sync(unsafe_now)
        ):
            return {"execution": ExecutionOutcome(status="approved", reason=LOSS_REPORTED)}
        outcome = await self._deps.gateway.call(
            "execute", "execute_approved_action", {"proposal_id": proposal_id}
        )
        if outcome.result is not None:
            result = ExecutionOutcome(
                status=outcome.result["status"], reason=outcome.result["reason"]
            )
            return {"execution": result}

        # No answer does not mean no effect: the record says what happened.
        status = await anyio.to_thread.run_sync(stored_status)
        if status == "approved":
            raise ExecutionUnconfirmed("no answer, and the proposal is not executed")
        return {"execution": ExecutionOutcome(status=status, reason=str(status))}

    async def escalate(self, state: RunState) -> RunState:
        made, ids = list(state.get("escalations", [])), list(state.get("escalation_ids", []))
        for reason in escalation_reasons(state):
            result = await self._write("escalate", "create_escalation", {"reason": reason})
            if reason not in made:
                made.append(reason)
                ids.append(result["escalation_id"])
        return {"escalations": made, "escalation_ids": ids}

    async def ask_customer(self, state: RunState) -> RunState:
        if state["fields"] is None:  # the model could not read the ticket
            text, basis = reply.QUESTIONS["transaction_details"], []
        else:
            text, basis = reply.outcome_text(state), state["decision"].policy_basis
        return {"response": text, "response_source": "template", "citations": basis}

    async def respond(self, state: RunState) -> RunState:
        """Code states the outcome. Only a plain policy question gets a model's explanation.

        About money or a card the model says nothing: no word filter could prove that its
        paragraph does not claim something that did not happen.
        """
        text, basis = reply.outcome_text(state), state["decision"].policy_basis
        if state["decision"].rule != "policy_answer":
            return {
                "response": reply.with_sources(text, basis),
                "response_source": "template",
                "response_note": None,
                "citations": basis,
            }
        offered = state["policy_chunks"]
        basis = [Citation(c.source_id, c.version, c.section) for c in offered[:1]]
        request = prompts.explanation_request(
            text, prompts.ticket_text(state["subject"], state["messages"]), offered
        )

        def explain() -> tuple[str, list[Citation], str | None]:
            try:
                answer = self._deps.llm.complete_json(
                    prompts.EXPLANATION_PROMPT,
                    request,
                    prompts.EXPLANATION_SCHEMA,
                    max_tokens=MAX_TOKENS,
                ).data
            except LLMError as exc:  # the outcome is known and must still reach the customer
                return "", [], type(exc).__name__
            explanation = answer.get("explanation")
            if not isinstance(explanation, str):
                return "", [], "malformed"
            cited = prompts.parse_citations(answer.get("citations"))
            problem = reply.explanation_problem(explanation, cited, text, offered)
            return explanation.strip(), cited or [], problem

        explanation, cited, problem = await anyio.to_thread.run_sync(explain)
        if problem is None:
            citations = list(dict.fromkeys([*basis, *cited]))
            text = f"{text}\n\n{explanation}"
        else:
            citations = list(basis)
        return {
            "response": reply.with_sources(text, citations),
            "response_source": "template" if problem else "model",
            "response_note": problem,
            "citations": citations,
        }

    async def save(self, state: RunState) -> RunState:
        run_status, ticket_status = ending_of(state)
        ending = runs.Ending(run_status, ticket_status, state["response"], final_state(state))
        await anyio.to_thread.run_sync(runs.finish, self._deps.app, state["run_id"], ending)
        return {}


# --- what follows from the state: pure --------------------------------------------------


def escalation_reasons(state: RunState) -> list[EscalationReason]:
    """Why the case goes to a person now: the latest thing that went wrong, else the rules."""
    refusal = state.get("proposal_refusal")
    if refusal is not None:
        return [CLOSED_PROPOSALS.get(refusal, "action_refused")]
    execution = state.get("execution")
    if execution is not None:
        if execution.reason == LOSS_REPORTED:
            return ["suspected_fraud"]
        expired = execution.status == "expired" or execution.reason == "proposal_expired"
        return ["expired_proposal" if expired else "action_refused"]
    approval = state.get("approval")
    if approval in ("rejected", "expired"):
        return ["rejected_proposal" if approval == "rejected" else "expired_proposal"]
    return list(state["decision"].escalation_reasons)


def ending_of(state: RunState) -> tuple[runs.RunEnding, runs.TicketEnding]:
    decision = state.get("decision")
    if decision is None:  # clarify, or a ticket the model could not read
        return "completed", "awaiting_customer"
    execution = state.get("execution")
    executed = execution is not None and execution.took_effect
    with_people = decision.outcome == "escalate_only" or (
        decision.outcome == "propose" and not executed
    )
    if with_people:
        return "escalated", "escalated"
    if state.get("escalations"):
        return "completed", "escalated"
    if decision.outcome == "ask_customer":
        return "completed", "awaiting_customer"
    if decision.rule in ("reversal_wait", "pending_wait"):
        return "completed", "open"  # the money is still out: never "resolved"
    if decision.rule == "policy_answer" and state["response_source"] == "template":
        return "completed", "open"  # the reply names the policy but does not explain it
    return "completed", "resolved"


def final_state(state: RunState) -> dict[str, Any]:
    """What the run screen shows. Tool results are in `tool_invocations`, not repeated here."""

    def dump(value: Any) -> Any:
        return value.model_dump(mode="json") if value is not None else None

    return {
        "fields": dump(state.get("fields")),
        "intent": state.get("intent"),
        "workflow": state.get("workflow"),
        "intent_confidence": state.get("intent_confidence"),
        "uncertain": state.get("uncertain"),
        "policy_sufficient": state.get("policy_sufficient"),
        "tool_calls_used": state.get("tool_calls_used", 0),
        "decision": dump(state.get("decision")),
        "proposal_id": state.get("proposal_id"),
        "proposal_refusal": state.get("proposal_refusal"),
        "approval": state.get("approval"),
        "execution": dump(state.get("execution")),
        "escalations": state.get("escalations", []),
        "response": state["response"],
        "response_source": state["response_source"],
        "response_note": state.get("response_note"),
        "citations": [
            {"source_id": c.source_id, "version": c.version, "section": c.section}
            for c in state["citations"]
        ],
    }


def after_understand(state: RunState) -> str:
    return "ask_customer" if state["fields"] is None else "classify"


def after_classify(state: RunState) -> str:
    """An uncertain guess picks nothing. Without a record to look up, ask instead."""
    fields = state["fields"] or ExtractedFields()
    nothing_to_check = not rules.names_a_transaction(fields) and not rules.reports_loss(
        None, state["subject"], state["messages"]
    )
    return "clarify" if state["uncertain"] and nothing_to_check else "retrieve"


def after_validate(state: RunState) -> str:
    return "escalate" if state["decision"].escalation_reasons else _by_outcome(state["decision"])


def _by_outcome(decision: Decision) -> str:
    return {"propose": "propose", "ask_customer": "ask_customer"}.get(decision.outcome, "respond")


def after_escalate(state: RunState) -> str:
    """Escalation comes before a proposal, and again after one that came to nothing."""
    tried = "proposal_id" in state
    return "respond" if tried else _by_outcome(state["decision"])


def after_propose(state: RunState) -> str:
    return "escalate" if state["proposal_id"] is None else "wait_for_approval"


def after_wait(state: RunState) -> str:
    return "execute" if state["approval"] == "approved" else "escalate"


def after_execute(state: RunState) -> str:
    return "respond" if state["execution"].took_effect else "escalate"


# --- audit ------------------------------------------------------------------------------


def _summary(name: str, update_: RunState) -> dict[str, Any]:
    """What a step found, without customer text. The run screen's timeline shows this."""
    if name == "understand":
        fields = update_["fields"]
        stated = fields.model_dump(mode="json", exclude_none=True) if fields else None
        return {"fields": stated}
    if name == "classify":
        keys = ("intent", "workflow", "intent_confidence", "uncertain")
        return {k: update_.get(k) for k in keys}
    if name == "retrieve":
        chunks = update_["policy_chunks"]
        return {
            "sufficient": update_["policy_sufficient"],
            "chunks": [
                c.model_dump(include={"source_id", "version", "section", "score"}) for c in chunks
            ],
        }
    if name == "investigate":
        return {
            "tool_calls": update_["tool_calls_used"],
            "matches": [m.transaction_id for m in update_["facts"].matches],
        }
    if name == "validate":
        return update_["decision"].model_dump(mode="json")
    if name == "execute":
        return update_["execution"].model_dump(mode="json")
    shown = ("proposal_id", "proposal_refusal", "approval", "escalations", "response_source")
    notes: dict[str, Any] = {k: v for k, v in update_.items() if k in shown}
    if update_.get("response_note"):
        notes["response_note"] = update_["response_note"]
    return notes


def _audited(deps: AgentDeps, name: str, node: Node) -> Node:
    """One audit event per finished or failed step. A pause is neither, so it writes none."""

    def write(run_id: UUID, event: str, payload: dict[str, Any], started: float) -> None:
        payload = {**payload, "duration_ms": round((time.monotonic() - started) * 1000)}
        with deps.app.begin() as conn:
            runs.record_event(conn, run_id, event, payload)

    async def run(state: RunState) -> RunState:
        started = time.monotonic()
        try:
            result = await node(state)
        except GraphBubbleUp:
            raise
        except Exception as exc:
            payload = {"error": type(exc).__name__}
            await anyio.to_thread.run_sync(
                write, state["run_id"], f"node.{name}.failed", payload, started
            )
            raise
        await anyio.to_thread.run_sync(
            write, state["run_id"], f"node.{name}", _summary(name, result), started
        )
        return result

    return run


def build_graph(deps: AgentDeps, checkpointer: BaseCheckpointSaver[str]) -> Graph:
    nodes = Nodes(deps)
    graph = StateGraph(RunState)
    for name in (
        "understand",
        "classify",
        "clarify",
        "retrieve",
        "investigate",
        "validate",
        "propose",
        "wait_for_approval",
        "execute",
        "escalate",
        "ask_customer",
        "respond",
        "save",
    ):
        graph.add_node(name, _audited(deps, name, getattr(nodes, name)))
    graph.add_edge(START, "understand")
    graph.add_conditional_edges("understand", after_understand, ["classify", "ask_customer"])
    graph.add_conditional_edges("classify", after_classify, ["clarify", "retrieve"])
    graph.add_edge("retrieve", "investigate")
    graph.add_edge("investigate", "validate")
    graph.add_conditional_edges(
        "validate", after_validate, ["escalate", "propose", "ask_customer", "respond"]
    )
    graph.add_conditional_edges("escalate", after_escalate, ["propose", "ask_customer", "respond"])
    graph.add_conditional_edges("propose", after_propose, ["wait_for_approval", "escalate"])
    graph.add_conditional_edges("wait_for_approval", after_wait, ["execute", "escalate"])
    graph.add_conditional_edges("execute", after_execute, ["respond", "escalate"])
    graph.add_edge("respond", "save")
    graph.add_edge("clarify", "save")
    graph.add_edge("ask_customer", "save")
    graph.add_edge("save", END)
    return graph.compile(checkpointer=checkpointer)
