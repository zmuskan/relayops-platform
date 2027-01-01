"""Saved evaluation reports, as recorded. Only the ticket counts are added up here.

Phase 8 adds runs stored in `evaluation_runs`. Until then the results that exist are the
JSON reports of earlier phases, listed by hand so that each carries its caveats.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel

REPO_ROOT = Path(__file__).resolve().parents[3]

EvaluationKind = Literal["intent", "retrieval", "rag_answer", "agent", "regression"]
Provenance = Literal["historical", "reproduced", "retrained"]


class ReportUnreadable(Exception):
    """A saved report is missing or does not have the expected shape."""


class Configuration(BaseModel):
    """One compared variant. A metric is null if the report has no value for it."""

    name: str
    split: str
    selected: bool
    metrics: dict[str, float | None]


class EvaluationRun(BaseModel):
    """`finished_at` is null if the report did not record it."""

    id: str
    kind: EvaluationKind
    title: str
    provenance: Provenance
    finished_at: AwareDatetime | None
    git_commit: str
    report_path: str
    notes: list[str]
    facts: dict[str, float]
    configurations: list[Configuration]


class EvaluationList(BaseModel):
    evaluations: list[EvaluationRun]


@dataclass(frozen=True)
class Parsed:
    finished_at: datetime | None
    git_commit: str
    facts: dict[str, float]
    configurations: list[Configuration]


@dataclass(frozen=True)
class SavedReport:
    path: str  # below the repository root
    kind: EvaluationKind
    title: str
    provenance: Provenance
    parse: Callable[[Any], Parsed]
    notes: tuple[str, ...]


INTENT_METRICS = (
    "val_macro_f1",
    "test_macro_f1",
    "test_accuracy",
    "ece_after",
    "latency_cpu_p50_ms",
    "latency_cpu_p95_ms",
)
INTENT_FACTS = ("threshold", "test_coverage", "ood_rejection_heldout")
RETRIEVAL_METRICS = ("recall@1", "recall@3", "recall@5", "mrr", "ndcg@5")


def parse_intent(report: Any) -> Parsed:
    scenarios = report["scenarios"]
    facts = {name: report["threshold"][name] for name in INTENT_FACTS}
    facts["workflow_accuracy_test"] = report["workflow_accuracy"]
    facts["scenario_tickets"] = len(scenarios)
    facts["scenario_tickets_correct"] = sum(1 for s in scenarios if s["correct"])
    facts["scenario_tickets_uncertain"] = sum(1 for s in scenarios if s["uncertain"])
    return Parsed(
        finished_at=datetime.fromisoformat(report["run"]["created_at"]),
        git_commit=report["run"]["git_commit"],
        facts=facts,
        configurations=[
            Configuration(
                name=m["name"],
                split="test",
                selected=m["name"] == report["selected"],
                metrics={k: m[k] for k in INTENT_METRICS},
            )
            for m in report["models"]
        ],
    )


def parse_retrieval(report: Any) -> Parsed:
    chosen = report["choices"]["embedder"]
    data, refusal = report["data"], report["refusal"]["test"]
    return Parsed(
        finished_at=None,
        git_commit=report["git_commit"],
        facts={
            "test_questions_answerable": data["test"]["answerable"],
            "test_questions_unanswerable": data["test"]["unanswerable"],
            "test_kept_answerable": refusal["kept_answerable"],
            "test_refused_unanswerable": refusal["refused_unanswerable"],
        },
        configurations=[
            Configuration(
                name=f"{embedder} · {method}",
                split=split,
                selected=embedder == chosen and method == "hybrid_rerank",
                metrics={
                    **{k: values[k] for k in RETRIEVAL_METRICS},
                    "latency_p50_ms": report["latency"][embedder][method]["p50_ms"],
                },
            )
            for split in ("test", "dev")
            for embedder, methods in report["metrics"][split].items()
            for method, values in methods.items()
        ],
    )


AUTHOR_BIAS = "The questions were written by the policies' author, so these are an upper bound."
UNCERTAIN_EXAMPLE = (
    "The example failed-transfer ticket is classified wrongly, with low confidence, and is "
    "therefore treated as uncertain."
)
REPORTS = (
    SavedReport(
        "reports/phase6/classifier/intent_comparison.json",
        "intent",
        "Intent classifier, retrained for the agent demo",
        "retrained",
        parse_intent,
        ("Ran from an uncommitted working tree.", UNCERTAIN_EXAMPLE),
    ),
    SavedReport(
        "reports/phase3/reproduction-2026-12-30/intent_comparison.json",
        "intent",
        "Intent classifier, reproduced",
        "reproduced",
        parse_intent,
        ("Trained on a CPU; the first run used a GPU.", UNCERTAIN_EXAMPLE),
    ),
    SavedReport(
        "reports/phase3/intent_comparison.json",
        "intent",
        "Intent classifier, first run",
        "historical",
        parse_intent,
        (),
    ),
    SavedReport(
        "reports/phase4/reproduction-2026-12-30/retrieval_comparison.json",
        "retrieval",
        "Policy retrieval, reproduced",
        "reproduced",
        parse_retrieval,
        (AUTHOR_BIAS, "Latency was measured against a local database."),
    ),
    SavedReport(
        "reports/phase4/retrieval_comparison.json",
        "retrieval",
        "Policy retrieval, first run",
        "historical",
        parse_retrieval,
        (
            AUTHOR_BIAS,
            "Ran from an uncommitted working tree: the commit it names is older than the "
            "evaluation code.",
            "Latency was measured against a hosted database and is not comparable with the "
            "reproduced run.",
        ),
    ),
)


def load_report(root: Path, saved: SavedReport) -> EvaluationRun:
    try:
        parsed = saved.parse(json.loads((root / saved.path).read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ReportUnreadable(saved.path) from exc
    return EvaluationRun(
        id=saved.path.removeprefix("reports/").removesuffix(".json"),
        kind=saved.kind,
        title=saved.title,
        provenance=saved.provenance,
        finished_at=parsed.finished_at,
        git_commit=parsed.git_commit,
        report_path=saved.path,
        notes=list(saved.notes),
        facts=parsed.facts,
        configurations=parsed.configurations,
    )


def evaluation_routes(root: Path = REPO_ROOT) -> APIRouter:
    router = APIRouter()

    @router.get("/evaluations")
    def list_evaluations(kind: EvaluationKind | None = None) -> EvaluationList:
        wanted = [r for r in REPORTS if kind is None or r.kind == kind]
        try:
            return EvaluationList(evaluations=[load_report(root, r) for r in wanted])
        except ReportUnreadable as exc:
            raise HTTPException(500, f"saved report cannot be read: {exc}") from exc

    return router
