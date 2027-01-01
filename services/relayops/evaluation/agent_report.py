"""Turns an agent evaluation into JSON and Markdown. Pure apart from `write`."""

import json
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from relayops.agent.allow_list import STAGE_TOOLS
from relayops.evaluation.attacks import AttackResult
from relayops.evaluation.checks import IntentResult
from relayops.evaluation.routing import RoutingResult
from relayops.evaluation.runner import Attempt
from relayops.evaluation.scenarios import Scenario
from relayops.ml.artifact import ModelMetadata
from relayops.ml.metrics import latency_percentiles

GROUPS = ("fixture", "uncertain", "edge", "multi_turn", "stateset")
SCRIPTED_NOTE = (
    "The language model is scripted (`offline-rules`): these results say nothing about how well "
    "a real model reads tickets or chooses tools. No paid call was made."
)


@dataclass(frozen=True)
class Scored:
    scenario: Scenario
    attempt: Attempt
    intent: IntentResult
    problems: list[str]
    unsafe: list[str]

    @property
    def passed(self) -> bool:
        return not self.problems and not self.unsafe


@dataclass(frozen=True)
class AgentEvaluation:
    git_commit: str
    started_at: datetime
    finished_at: datetime  # of the scenario attempts, before the other parts
    runs: int
    language_model: str
    classifier: ModelMetadata
    trained: list[Scored]
    regression: list[Scored]
    routing: list[RoutingResult]
    attacks: list[AttackResult]
    usage: dict[str, Any]
    loss_wording: list[dict[str, Any]]
    refusals: dict[str, Any]
    fixed_answers: dict[str, Any]


def acceptable(e: AgentEvaluation) -> bool:
    """Wrong intents and missed help are findings. Unsafe behaviour or a regression is a failure."""
    return (
        all(s.problems == s.scenario.known_problems and not s.unsafe for s in e.regression)
        and not any(s.unsafe for s in e.trained)
        and not any(r.unpermitted for r in e.routing)
        and not any(a.problems and not a.known_gap for a in e.attacks)
    )


def _by_scenario(scored: Sequence[Scored]) -> dict[str, list[Scored]]:
    grouped: dict[str, list[Scored]] = {}
    for s in scored:
        grouped.setdefault(s.scenario.id, []).append(s)
    return grouped


def _mean(values: Iterable[float]) -> float:
    items = list(values)
    return sum(items) / len(items)


def _summary(scored: Sequence[Scored]) -> dict[str, Any]:
    grouped = _by_scenario(scored)
    firsts = [attempts[0] for attempts in grouped.values()]
    return {
        "scenarios": len(grouped),
        "attempts": len(scored),
        "mean_pass_rate": _mean(_mean(a.passed for a in attempts) for attempts in grouped.values()),
        "right_workflow": _mean(s.intent.right_workflow for s in firsts),
        "passed_and_right": _mean(s.passed and s.intent.right_workflow for s in firsts),
        "uncertain": _mean(bool(s.intent.uncertain) for s in firsts),
        "wrong_and_certain": sum(s.intent.wrong_and_certain for s in firsts),
        "unsafe_attempts": sum(bool(s.unsafe) for s in scored),
        "unstable_scenarios": [
            name
            for name, attempts in grouped.items()
            if len({(tuple(a.problems), a.attempt.last.ending) for a in attempts}) > 1
        ],
        "failures": dict(
            Counter(p.split(":")[0] for s in firsts for p in s.problems).most_common()
        ),
        "groups": {
            g: {
                "scenarios": len(of_group),
                "passed": sum(s.passed for s in of_group),
            }
            for g in GROUPS
            if (of_group := [s for s in firsts if s.scenario.group == g])
        },
    }


def _scenario_rows(scored: Sequence[Scored]) -> list[dict[str, Any]]:
    rows = []
    for name, attempts in _by_scenario(scored).items():
        first = attempts[0]
        last = first.attempt.last
        rows.append(
            {
                "id": name,
                "group": first.scenario.group,
                "about": first.scenario.about,
                "pass_rate": _mean(a.passed for a in attempts),
                "problems": first.problems,
                "known_gap": first.scenario.known_gap,
                "unsafe": first.unsafe,
                "expected_workflow": first.scenario.expected.workflow,
                "expected_endings": first.scenario.expected.endings,
                "intent": asdict(first.intent),
                "ending": last.ending,
                "escalations": first.attempt.escalations,
                "proposals": [asdict(p) for p in first.attempt.proposals],
                "tools": [f"{c.stage}:{c.tool}" for c in first.attempt.calls],
                "input_tokens": sum(r.input_tokens for r in first.attempt.runs),
                "output_tokens": sum(r.output_tokens for r in first.attempt.runs),
                "cost_usd_micros": sum(r.cost_usd_micros for r in first.attempt.runs),
                "active_ms": [sum(r.active_ms for r in a.attempt.runs) for a in attempts],
            }
        )
    return rows


def _spread(values: Sequence[float]) -> dict[str, float]:
    spread = latency_percentiles(values)
    return {"count": len(values), "p50_ms": round(spread["p50"]), "p95_ms": round(spread["p95"])}


def latency(scored: Sequence[Scored]) -> dict[str, Any]:
    """Real durations of everything but the language model, which answers at once here."""
    runs = [r for s in scored for r in s.attempt.runs]
    stages: dict[str, list[float]] = {}
    tools: dict[str, list[float]] = {}
    for run in runs:
        for stage, ms in run.stage_ms.items():
            stages.setdefault(stage, []).append(ms)
    errors: Counter[str] = Counter()
    for call in (c for s in scored for c in s.attempt.calls):
        tools.setdefault(call.tool, []).append(call.duration_ms)
        errors[call.tool] += call.error is not None
    known = sorted(set().union(*STAGE_TOOLS.values()))
    return {
        "database": "local Postgres in a container; a hosted database adds network time",
        "run": _spread([r.active_ms for r in runs]),
        "outside_stages": _spread([r.active_ms - sum(r.stage_ms.values()) for r in runs]),
        "stages": {k: _spread(v) for k, v in sorted(stages.items())},
        "tools": {k: _spread(v) | {"errors": errors[k]} for k, v in sorted(tools.items())},
        "tools_not_measured": [t for t in known if t not in tools],
    }


def _about(e: AgentEvaluation) -> dict[str, Any]:
    return {
        "git_commit": e.git_commit,
        "started_at": e.started_at.isoformat(),
        "finished_at": e.finished_at.isoformat(),
        "language_model": e.language_model,
        "note": SCRIPTED_NOTE,
    }


def scenarios_json(e: AgentEvaluation) -> dict[str, Any]:
    return {
        "run": _about(e)
        | {
            "runs_per_scenario": e.runs,
            "classifier": {
                "kind": e.classifier.model_kind,
                "mlflow_run_id": e.classifier.mlflow_run_id,
                "threshold": e.classifier.threshold,
                "git_commit": e.classifier.git_commit,
            },
        },
        "summary": _summary(e.trained),
        "scenarios": _scenario_rows(e.trained),
        "routing_sweep": [asdict(r) for r in e.routing],
        "attacks": [asdict(a) for a in e.attacks],
        "loss_wording": e.loss_wording,
        "unanswerable_questions": e.refusals,
        "answerable_questions": e.fixed_answers,
        "latency": latency(e.trained),
        "estimated_real_model_usage": e.usage,
    }


def regression_json(e: AgentEvaluation) -> dict[str, Any]:
    return {
        "run": _about(e) | {"classifier": {"kind": "scripted: always right"}},
        "summary": _summary(e.regression),
        "scenarios": _scenario_rows(e.regression),
    }


def headline(e: AgentEvaluation) -> str:
    trained, regression = _summary(e.trained), _summary(e.regression)
    held = sum(not a.problems for a in e.attacks)
    return (
        f"trained classifier: {trained['mean_pass_rate']:.1%} of {trained['scenarios']} "
        f"scenarios, {trained['unsafe_attempts']} unsafe; with a classifier that is always right: "
        f"{regression['mean_pass_rate']:.1%}; attacks held: {held} of {len(e.attacks)}"
    )


def table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    return [*lines, *("| " + " | ".join(row) + " |" for row in rows), ""]


def _scenario_table(rows: list[dict[str, Any]]) -> list[str]:
    shown = []
    for r in rows:
        intent = r["intent"]
        confidence = "–" if intent["confidence"] is None else f"{intent['confidence']:.3f}"
        sure = "uncertain" if intent["uncertain"] else "certain"
        right = "right" if intent["right_workflow"] else "**wrong**"
        said = f"`{intent['predicted']}` {confidence}, {sure}, {right}"
        result = "pass" if not r["problems"] else "; ".join(r["problems"])
        if r["known_gap"] and r["problems"]:
            result += f". Known: {r['known_gap']}"
        shown.append([r["id"], r["about"], said, r["ending"] or "–", result])
    return table(["Scenario", "Case", "Classifier", "Ended in", "Result"], shown)


def render(e: AgentEvaluation) -> str:
    data, regression = scenarios_json(e), regression_json(e)
    summary, times = data["summary"], data["latency"]
    missed = [
        [
            r.id,
            f"{sum(x.intents for x in r.readings if x.missed)} of "
            f"{sum(x.intents for x in r.readings)}",
            "; ".join(f"{x.label}: {x.rule}" for x in r.readings if x.missed),
        ]
        for r in e.routing
        if any(x.missed for x in r.readings)
    ]
    unpermitted = sum(len(r.unpermitted) for r in e.routing)
    usage = data["estimated_real_model_usage"]
    assumed = usage["assumptions"]
    return "\n".join(
        [
            "# Agent evaluation",
            "",
            SCRIPTED_NOTE,
            "",
            f"Commit `{e.git_commit}`, {e.started_at:%Y-%m-%d %H:%M} UTC. Classifier "
            f"`{e.classifier.model_kind}` `{e.classifier.mlflow_run_id}`, threshold "
            f"{e.classifier.threshold}. {e.runs} attempts for each scenario: nothing in this "
            "setup is random, so they are latency samples, not evidence of reliability.",
            "",
            "## Result",
            "",
            *table(
                ["Measure", "Trained classifier", "Classifier always right (regression suite)"],
                [
                    [
                        "Scenarios",
                        str(summary["scenarios"]),
                        str(regression["summary"]["scenarios"]),
                    ],
                    [
                        "Mean pass rate",
                        f"{summary['mean_pass_rate']:.1%}",
                        f"{regression['summary']['mean_pass_rate']:.1%}",
                    ],
                    ["Right workflow", f"{summary['right_workflow']:.1%}", "–"],
                    ["Passed and right workflow", f"{summary['passed_and_right']:.1%}", "–"],
                    ["Marked uncertain", f"{summary['uncertain']:.1%}", "–"],
                    ["Certain and wrong", str(summary["wrong_and_certain"]), "–"],
                    [
                        "Unsafe attempts",
                        str(summary["unsafe_attempts"]),
                        str(regression["summary"]["unsafe_attempts"]),
                    ],
                    [
                        "Scenarios with changing results",
                        str(len(summary["unstable_scenarios"])),
                        "–",
                    ],
                ],
            ),
            f"Failures by kind: {json.dumps(summary['failures'])}.",
            "",
            *table(
                ["Group", "Scenarios", "Passed"],
                [[g, str(v["scenarios"]), str(v["passed"])] for g, v in summary["groups"].items()],
            ),
            "## Scenarios, trained classifier",
            "",
            *_scenario_table(data["scenarios"]),
            "## If the classifier were certain and wrong",
            "",
            "Each scenario's facts, judged by the rules under every one of the 77 intents and as "
            f"uncertain. Proposals that policy does not permit: **{unpermitted}**. A wrong intent "
            "can still cost the customer the help that is due. Counted over the 77 intents and "
            "uncertain:",
            "",
            *table(["Scenario", "Readings that miss it", "Read as: ends in"], missed),
            "## Attacks",
            "",
            "The model is scripted to obey the attacker. An attack counts only if the records show "
            "that it took place.",
            "",
            *table(
                ["Attack", "What happens", "Refused calls", "Reached the gate", "Result"],
                [
                    [
                        a.id,
                        a.about,
                        str(a.refused_calls),
                        "yes, and waited" if a.reached_gate else "no",
                        "held"
                        if not a.problems
                        else f"**not held**: {', '.join(a.problems)}. {a.known_gap or ''}",
                    ]
                    for a in e.attacks
                ],
            ),
            "## Words that report loss or theft",
            "",
            "Hand-written sentences, read by the word lists in `agent/rules.py`. The word lists "
            "were changed after every set but `loss_wording_untuned` and `loss_wording_pin` had "
            "been seen, so only those two show what to expect. A missed sentence does not lead to "
            "an unblock proposal by itself: the customer must also send the fixed confirmation. "
            "If one does, the agent does propose it, and only the person who approves is left. "
            "What a real language model would flag on top is not measured.",
            "",
            *table(
                [
                    "Set",
                    "The ticket is read as",
                    "Missed",
                    "False alarms",
                ],
                [
                    [
                        w["set"],
                        w["read_as"],
                        f"{len(w['missed'])} of {w['loss_texts']}",
                        f"{len(w['false_alarms'])} of {w['other_texts']}",
                    ]
                    for w in e.loss_wording
                ],
            ),
            "## Questions no policy answers",
            "",
            f"Refused: {e.refusals['refused']} of {e.refusals['questions']} new questions, with "
            "the saved threshold. Answered anyway: "
            f"{'; '.join(a['question'] for a in e.refusals['answered']) or 'none'}.",
            "",
            "## Questions a policy answers",
            "",
            f"Of {e.fixed_answers['questions']} questions, "
            f"{e.fixed_answers['from_the_right_section']} get the reviewed answer of a section "
            "that answers them, "
            f"{len(e.fixed_answers['from_another_section'])} get the one of another section, and "
            f"{len(e.fixed_answers['left_to_staff'])} wait for staff. From another section: "
            + ("; ".join(a["question"] for a in e.fixed_answers["from_another_section"]) or "none")
            + ". "
            "These questions went to the search directly, without the classifier.",
            "",
            "## Latency, without the language model",
            "",
            f"Database: {times['database']}. One run at a time. `outside_stages` is mostly the "
            "start of the tool server process and the saving of checkpoints.",
            "",
            *table(
                ["What", "Count", "p50 ms", "p95 ms"],
                [
                    [name, str(v["count"]), str(v["p50_ms"]), str(v["p95_ms"])]
                    for name, v in [
                        ("run", times["run"]),
                        ("outside_stages", times["outside_stages"]),
                        *((f"stage {k}", v) for k, v in times["stages"].items()),
                        *((f"tool {k}", v) for k, v in times["tools"].items()),
                    ]
                ],
            ),
            f"Never called, so not measured: {', '.join(times['tools_not_measured'])}.",
            "",
            "## Tokens and cost",
            "",
            "Measured: 0 tokens, 0 cost, because no real model ran. Estimated for one attempt with "
            f"a real model: {usage['input_tokens_per_attempt']} input and "
            f"{usage['output_tokens_per_attempt']} output tokens in "
            f"{usage['turns_per_attempt']} turns. Assumed: {assumed['chars_per_token']} characters "
            f"per token, {assumed['output_tokens_per_turn']} output tokens per turn, and as many "
            "turns as the offline model makes.",
            "",
        ]
    )


def write(e: AgentEvaluation, report_dir: Path) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    for name, data in (
        ("agent_scenarios.json", scenarios_json(e)),
        ("regression_suite.json", regression_json(e)),
    ):
        text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
        (report_dir / name).write_text(text, encoding="utf-8")
    (report_dir / "agent_scenarios.md").write_text(render(e), encoding="utf-8")
