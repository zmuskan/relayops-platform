"""Retrieval evaluation: every method x embedder, dev-only choices, test reporting.

Run with `python tasks.py eval-rag`. It takes the shared test-database lock, because
it re-ingests the test database once per embedder.
"""

import argparse
import hashlib
import json
import math
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from relayops.core.config import ConfigError, Settings, load_settings, role_url
from relayops.core.git import current_commit
from relayops.db import migrate
from relayops.db.engine import create_engine_for, psycopg_url
from relayops.db.roles import owner_url_for, passwords_from
from relayops.ingestion.documents import load_documents
from relayops.ingestion.embedder import EMBEDDERS, Embedder
from relayops.ingestion.ingest import CORPUS_DIR, ingest
from relayops.rag.metrics import SectionKey, mrr, ndcg_at_k, recall_at_k
from relayops.rag.report import render
from relayops.rag.rerank import RERANKER_MODEL, RERANKER_REVISION, CrossEncoderReranker, Reranker
from relayops.rag.retrieve import Method, Retriever

ROOT = Path(__file__).resolve().parents[3]
QUESTIONS_PATH = ROOT / "knowledge" / "evaluation" / "questions.jsonl"
CONFIG_PATH = ROOT / "knowledge" / "evaluation" / "rag_config.json"
REPORT_DIR = ROOT / "reports" / "phase4"

METHOD_NAMES: tuple[Method, ...] = ("vector", "bm25", "hybrid", "hybrid_rerank")
TOP_K = 5
WARMUP_QUERIES = 3
MIN_KEPT_ANSWERABLE = 0.95
EMBEDDER_TIE = 0.005
DEFAULT_EMBEDDER = "minilm"  # also used by the intent classifier
SUPERSEDED_SOURCE, SUPERSEDED_VERSION = "POL-DISPUTE", 1
LICENCES = {
    "sentence-transformers/all-MiniLM-L6-v2": "Apache-2.0",
    "BAAI/bge-small-en-v1.5": "MIT",
    RERANKER_MODEL: "Apache-2.0",
}


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    relevant: frozenset[SectionKey]
    answerable: bool
    tags: tuple[str, ...]


@dataclass(frozen=True)
class Record:
    """What one method returned for one question."""

    question: Question
    ranked: list[SectionKey]
    top_score: float | None  # None: nothing retrieved
    leaked_superseded: bool


@dataclass(frozen=True)
class ThresholdChoice:
    threshold: float
    kept_answerable: float
    refused_unanswerable: float
    note: str | None


@dataclass(frozen=True)
class EmbedderRun:
    records: dict[str, list[Record]]  # method -> one record per question
    latencies_ms: dict[str, list[float]]


def question_split(question: str) -> str:
    """dev / test assignment, stable across edits of other questions."""
    return "dev" if hashlib.sha256(question.encode("utf-8")).digest()[-1] % 2 == 0 else "test"


def load_questions(path: Path = QUESTIONS_PATH) -> list[Question]:
    questions: list[Question] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        relevant = frozenset((r["source_id"], r["section"]) for r in raw["relevant"])
        questions.append(
            Question(raw["id"], raw["question"], relevant, raw["answerable"], tuple(raw["tags"]))
        )
    return questions


def percentile(values: Sequence[float], pct: float) -> float:
    """Linear-interpolated percentile (numpy's default rule)."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * pct / 100
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def choose_embedder(dev_ndcg5: dict[str, float]) -> str:
    """Highest dev nDCG@5; unless it beats MiniLM by less than EMBEDDER_TIE."""
    best = max(dev_ndcg5, key=lambda name: dev_ndcg5[name])
    gap = dev_ndcg5[best] - dev_ndcg5.get(DEFAULT_EMBEDDER, dev_ndcg5[best])
    return DEFAULT_EMBEDDER if DEFAULT_EMBEDDER in dev_ndcg5 and gap < EMBEDDER_TIE else best


def refusal_rates(
    answerable_scores: Sequence[float], unanswerable_scores: Sequence[float], threshold: float
) -> tuple[float, float]:
    """(answerable kept, unanswerable refused); a score below the threshold is refused."""
    kept = sum(s >= threshold for s in answerable_scores) / len(answerable_scores)
    refused = sum(s < threshold for s in unanswerable_scores) / len(unanswerable_scores)
    return kept, refused


def choose_threshold_dev(
    dev_answerable_scores: Sequence[float], dev_unanswerable_scores: Sequence[float]
) -> ThresholdChoice:
    """Most unanswerable refused while keeping >= 95% of answerable (ties: lower threshold)."""
    best: ThresholdChoice | None = None
    for candidate in sorted({*dev_answerable_scores, *dev_unanswerable_scores}):
        kept, refused = refusal_rates(dev_answerable_scores, dev_unanswerable_scores, candidate)
        if kept >= MIN_KEPT_ANSWERABLE and (best is None or refused > best.refused_unanswerable):
            best = ThresholdChoice(candidate, kept, refused, None)
    if best is not None and best.refused_unanswerable > 0:
        return best
    fallback = min(dev_answerable_scores)
    kept, refused = refusal_rates(dev_answerable_scores, dev_unanswerable_scores, fallback)
    return ThresholdChoice(
        fallback, kept, refused, "no separating threshold: used the lowest dev answerable score"
    )


def mean_metrics(records: Sequence[Record]) -> dict[str, float]:
    """Mean Recall@1/3/5, MRR and nDCG@5 over the answerable records."""
    rows = []
    for r in records:
        if not r.question.answerable:
            continue
        relevant = set(r.question.relevant)
        rows.append(
            {
                "recall@1": recall_at_k(r.ranked, relevant, 1),
                "recall@3": recall_at_k(r.ranked, relevant, 3),
                "recall@5": recall_at_k(r.ranked, relevant, 5),
                "mrr": mrr(r.ranked, relevant),
                "ndcg@5": ndcg_at_k(r.ranked, relevant, 5),
            }
        )
    return {key: statistics.fmean(row[key] for row in rows) for key in rows[0]}


def _scores(records: Sequence[Record], answerable: bool) -> list[float]:
    """Top scores of one group; a question that retrieved nothing is always refused."""
    return [
        float("-inf") if r.top_score is None else r.top_score
        for r in records
        if r.question.answerable == answerable
    ]


def _by_split(records: Sequence[Record], split: str) -> list[Record]:
    return [r for r in records if question_split(r.question.question) == split]


def evaluate_embedder(retriever: Retriever, questions: Sequence[Question]) -> EmbedderRun:
    """Run every method over every question; time each single query after warm-up."""
    records: dict[str, list[Record]] = {}
    latencies: dict[str, list[float]] = {}
    for method in METHOD_NAMES:
        for warm in questions[:WARMUP_QUERIES]:
            retriever.retrieve(warm.question, method=method, top_k=TOP_K)
        records[method], latencies[method] = [], []
        for q in questions:
            started = time.perf_counter()
            result = retriever.retrieve(q.question, method=method, top_k=TOP_K)
            latencies[method].append((time.perf_counter() - started) * 1000)
            leaked = any(
                c.source_id == SUPERSEDED_SOURCE and c.version == SUPERSEDED_VERSION
                for c in result.chunks
            )
            ranked = [(c.source_id, c.section) for c in result.chunks]
            records[method].append(Record(q, ranked, result.top_score, leaked))
    return EmbedderRun(records, latencies)


def _models(embedder_ids: dict[str, str]) -> list[dict[str, str]]:
    pairs = [i.split("@", 1) for i in embedder_ids.values()]
    pairs.append([RERANKER_MODEL, RERANKER_REVISION])
    return [{"name": n, "revision": r, "licence": LICENCES[n]} for n, r in pairs]


def build_results(
    runs: dict[str, EmbedderRun],
    embedder_ids: dict[str, str],
    counts: dict[str, int],
    questions: Sequence[Question],
    git_commit: str,
) -> dict[str, Any]:
    """Turn raw runs into the report data. Choices see dev records only."""
    dev_ndcg5 = {
        name: mean_metrics(_by_split(run.records["hybrid_rerank"], "dev"))["ndcg@5"]
        for name, run in runs.items()
    }
    chosen = choose_embedder(dev_ndcg5)
    rerank = runs[chosen].records["hybrid_rerank"]
    dev_rerank, test_rerank = _by_split(rerank, "dev"), _by_split(rerank, "test")
    choice = choose_threshold_dev(_scores(dev_rerank, True), _scores(dev_rerank, False))

    def refusal(records: list[Record]) -> dict[str, float]:
        kept, refused = refusal_rates(
            _scores(records, True), _scores(records, False), choice.threshold
        )
        return {"kept_answerable": kept, "refused_unanswerable": refused}

    def split_counts(split: str) -> dict[str, int]:
        part = [q for q in questions if question_split(q.question) == split]
        return {
            "answerable": sum(q.answerable for q in part),
            "unanswerable": sum(not q.answerable for q in part),
        }

    return {
        "git_commit": git_commit,
        "data": {
            "dev": split_counts("dev"),
            "test": split_counts("test"),
            "documents": counts["documents"],
            "chunks": counts["chunks"],
        },
        "metrics": {
            split: {
                name: {m: mean_metrics(_by_split(rs, split)) for m, rs in run.records.items()}
                for name, run in runs.items()
            }
            for split in ("dev", "test")
        },
        "choices": {
            "embedder": chosen,
            "embedder_id": embedder_ids[chosen],
            "embedder_rule": (
                f"highest dev nDCG@5 of hybrid_rerank; unless it beats {DEFAULT_EMBEDDER} by "
                f"less than {EMBEDDER_TIE}, then {DEFAULT_EMBEDDER}"
            ),
            "dev_ndcg5_hybrid_rerank": dev_ndcg5,
            "rerank_min_score": choice.threshold,
            "threshold_rule": (
                "among dev top-reranker scores, refuse the most unanswerable questions "
                f"while keeping at least {MIN_KEPT_ANSWERABLE:.0%} of answerable ones"
            ),
            "threshold_note": choice.note,
        },
        "refusal": {"dev": refusal(dev_rerank), "test": refusal(test_rerank)},
        "version_traps": {
            name: {
                "questions": sum("version_trap" in q.tags for q in questions),
                "leaks": {
                    m: sum(r.leaked_superseded for r in rs if "version_trap" in r.question.tags)
                    for m, rs in run.records.items()
                },
            }
            for name, run in runs.items()
        },
        "latency": {
            name: {
                m: {"p50_ms": percentile(ls, 50), "p95_ms": percentile(ls, 95)}
                for m, ls in run.latencies_ms.items()
            }
            for name, run in runs.items()
        },
        "per_question": {
            name: {
                m: [
                    {
                        "id": r.question.id,
                        "ranked": [list(key) for key in r.ranked],
                        "top_score": r.top_score,
                    }
                    for r in rs
                ]
                for m, rs in run.records.items()
            }
            for name, run in runs.items()
        },
        "models": _models(embedder_ids),
    }


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _json(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def adopt_choices(settings: Settings, results: dict[str, Any]) -> None:
    """Make the chosen embedder and threshold the project's, and re-ingest dev with them."""
    choices = results["choices"]
    config = {
        "embedder": choices["embedder"],
        "embedder_id": choices["embedder_id"],
        "rerank_min_score": choices["rerank_min_score"],
        "chosen_on": "dev",
        "git_commit": results["git_commit"],
    }
    _write(CONFIG_PATH, _json(config))
    dev_engine = create_engine_for(psycopg_url(owner_url_for(settings, "dev")))
    try:
        ingest(dev_engine, load_documents(CORPUS_DIR), EMBEDDERS[choices["embedder"]]())
    finally:
        dev_engine.dispose()


def run_evaluation(settings: Settings, reranker: Reranker) -> dict[str, Any]:
    """Score both embedders on the test DB."""
    git_commit = current_commit(ROOT)  # before the run, which may outlive an edit
    questions = load_questions()
    documents = load_documents(CORPUS_DIR)
    test_owner = owner_url_for(settings, "test")
    owner_engine = create_engine_for(psycopg_url(test_owner))
    readonly_engine = create_engine_for(
        role_url(test_owner, "relay_readonly", passwords_from(settings)["relay_readonly"])
    )
    runs: dict[str, EmbedderRun] = {}
    ids: dict[str, str] = {}
    counts: dict[str, int] = {}
    try:
        with migrate.test_database_lock(owner_engine):
            for name, factory in EMBEDDERS.items():
                embedder: Embedder = factory()
                counts = ingest(owner_engine, documents, embedder)
                retriever = Retriever(readonly_engine, embedder, reranker, float("-inf"))
                runs[name] = evaluate_embedder(retriever, questions)
                ids[name] = embedder.id
                print(f"scored {name}", flush=True)
    finally:
        owner_engine.dispose()
        readonly_engine.dispose()

    return build_results(runs, ids, counts, questions, git_commit)


def write_report(results: dict[str, Any], report_dir: Path) -> None:
    _write(report_dir / "retrieval_comparison.json", _json(results))
    _write(report_dir / "retrieval_comparison.md", render(results))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m relayops.rag.evaluate")
    parser.add_argument(
        "--report-dir",
        type=Path,
        help="reproduce: write the report here; keep rag_config.json and the dev database",
    )
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    started = time.perf_counter()
    results = run_evaluation(settings, CrossEncoderReranker())
    if args.report_dir is None:
        adopt_choices(settings, results)
    write_report(results, args.report_dir or REPORT_DIR)
    choices = results["choices"]
    print(f"embedder={choices['embedder']} rerank_min_score={choices['rerank_min_score']:.4f}")
    print(f"wall_seconds={time.perf_counter() - started:.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
