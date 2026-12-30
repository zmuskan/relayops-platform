"""The per-stage allow-list of design §5, written out again so a change must be deliberate."""

import pytest

from relayops.agent.allow_list import INJECTED, SCOPE_ARGUMENTS, STAGE_TOOLS, is_allowed

READ_TOOLS = {
    "get_customer_profile",
    "get_account_summary",
    "get_transaction_history",
    "get_transaction_status",
    "get_transfer_details",
    "get_ticket_history",
    "search_knowledge_base",
}
WRITE_TOOLS = {"propose_refund", "create_escalation", "execute_approved_action"}
EXPECTED = {
    "investigate": READ_TOOLS,
    "propose": {"propose_refund", "create_escalation"},
    "escalate": {"create_escalation"},
    "execute": {"execute_approved_action"},
}
OTHER_STAGES = ["understand", "classify", "clarify", "retrieve", "validate", "wait_for_approval"]
OTHER_STAGES += ["ask_customer", "respond", "save", "", "INVESTIGATE", "unknown"]


@pytest.mark.parametrize("stage", [*EXPECTED, *OTHER_STAGES])
@pytest.mark.parametrize("tool", sorted(READ_TOOLS | WRITE_TOOLS | {"unknown_tool"}))
def test_stage_allows_exactly_the_designed_tools(stage: str, tool: str) -> None:
    assert is_allowed(stage, tool) == (tool in EXPECTED.get(stage, set()))


def test_every_listed_tool_declares_its_injected_arguments() -> None:
    assert set(INJECTED) == set().union(*STAGE_TOOLS.values())
    assert set().union(*INJECTED.values()) <= SCOPE_ARGUMENTS


def test_allow_list_cannot_be_changed_at_runtime() -> None:
    with pytest.raises(TypeError):
        STAGE_TOOLS["investigate"] = frozenset()  # type: ignore[index]
