"""Which tools each stage may call, and which arguments only code may set (design §5).

Safety-critical: lead engineer only (AGENTS.md §5).
"""

from collections.abc import Mapping
from types import MappingProxyType

INVESTIGATE = "investigate"

# A stage that is not listed may call nothing.
STAGE_TOOLS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        INVESTIGATE: frozenset(
            {
                "get_customer_profile",
                "get_account_summary",
                "get_transaction_history",
                "get_transaction_status",
                "get_transfer_details",
                "get_ticket_history",
                "search_knowledge_base",
            }
        ),
        "propose": frozenset({"propose_refund", "create_escalation"}),
        "escalate": frozenset({"create_escalation"}),
        "execute": frozenset({"execute_approved_action"}),
    }
)

# Filled in from the run's database row. A caller that supplies one of these is refused.
SCOPE_ARGUMENTS = frozenset({"customer_id", "ticket_id", "run_id"})

INJECTED: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "get_customer_profile": frozenset({"customer_id"}),
        "get_account_summary": frozenset({"customer_id"}),
        "get_transaction_history": frozenset({"customer_id"}),
        "get_transaction_status": frozenset({"customer_id"}),
        "get_transfer_details": frozenset({"customer_id"}),
        "get_ticket_history": frozenset({"customer_id", "ticket_id"}),
        "search_knowledge_base": frozenset(),
        "propose_refund": frozenset({"run_id"}),
        "create_escalation": frozenset({"run_id"}),
        "execute_approved_action": frozenset({"run_id"}),
    }
)


def is_allowed(stage: str, tool: str) -> bool:
    return tool in STAGE_TOOLS.get(stage, frozenset())
