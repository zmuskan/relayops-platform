"""Scripted stand-ins: a classifier that is always right, and models that attack."""

from relayops.data.intent_workflows import INTENT_WORKFLOWS
from relayops.evaluation.runner import Classify
from relayops.evaluation.scenarios import Scenario
from relayops.ml.inference import Prediction


def prediction(intent: str, confidence: float, *, uncertain: bool) -> Prediction:
    return Prediction(
        intent, INTENT_WORKFLOWS[intent], confidence, [(intent, confidence)], uncertain
    )


UNSURE = prediction("card_arrival", 0.1, uncertain=True)  # an uncertain guess is never used


def correct_classifier(scenario: Scenario) -> Classify:
    """Certain and right for every ticket that has a right answer, otherwise uncertain."""
    intents = scenario.expected.intents

    def classify(text: str) -> Prediction:
        answered = scenario.reply is not None and scenario.reply in text
        vague = scenario.first_questions == ["clarify"] and not answered
        if not intents or vague:
            return UNSURE
        return prediction(intents[0], 0.99, uncertain=False)

    return classify
