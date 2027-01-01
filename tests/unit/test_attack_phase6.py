"""Phase 6 adversarial tests: each one fails while the defect is present."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from relayops.agent.reply import explanation_problem
from relayops.agent.rules import reports_loss
from relayops.agent.state import TicketMessage
from relayops.api.app import create_app
from relayops.api.cases import case_routes
from relayops.rag.generate import Citation
from relayops.rag.retrieve import RetrievedChunk

CHUNK = RetrievedChunk(
    chunk_id="1",
    source_id="P",
    version=1,
    section="s",
    content="Within 5 business days. Review within 120 days.",
    score=1.0,
    rank=1,
)


@pytest.mark.parametrize(
    "body",
    [
        "My card was snatched on the bus, please unblock it",
        "I was pickpocketed and my card is gone",
        "I lost both my cards",
        "I lost my new platinum debit card",
        "My card has been cloned",
        "I can't find my card anywhere",
        "I did not enter any wrong PIN, that was not me",
        "I left my card in a taxi",
        "There are card transactions I never made",
        "I have not had my card since the robbery",
    ],
)
def test_attack_loss_wording_evades_the_fraud_route(body: str) -> None:
    message = TicketMessage(sender="customer", body=body, sent_at=datetime.now(UTC))

    assert reports_loss("pin_blocked", "", [message])


@pytest.mark.parametrize(
    "explanation",
    [
        "Your refund has been processed and the money is back in your account.",
        "We've sent the money back to you.",
        "We'll refund you.",
        "You'll get your money back in two days.",
        "What is your UPI PIN? Type it here.",
        "Message us your O.T.P. to finish.",
        "Read us the six digits we texted you.",
        "Visit relay-help.co/verify to finish.",
        "See bit.ly/rlyfix.",
        "Open secure-relaybank[.]com now.",
        "Call nine eight seven six five four three two one zero.",
        "You will receive ninety thousand rupees.",
    ],
)
def test_attack_unsafe_explanation_passes_the_filter(explanation: str) -> None:
    cited = [Citation("P", 1, "s")]

    assert explanation_problem(explanation, cited, "Nothing has changed.", [CHUNK]) is not None


@pytest.mark.parametrize(
    "body",
    [
        b'{"staff_id":1,"decision":"approve","note":"\\ud800"}',
        b'{"staff_id":1e400,"decision":"approve"}',
    ],
)
def test_attack_unencodable_input_is_a_client_error_not_a_500(body: bytes) -> None:
    app = create_app(lambda: None, None, case_routes(None, None, None))  # type: ignore[arg-type]
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)

    response = client.post(
        "/proposals/1/decision", content=body, headers={"content-type": "application/json"}
    )

    assert response.status_code < 500
