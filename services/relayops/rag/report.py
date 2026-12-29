"""Render the retrieval comparison as Markdown. Pure: results dict in, text out."""

from typing import Any

METHODS = ("vector", "bm25", "hybrid", "hybrid_rerank")
METRIC_COLUMNS = ("recall@1", "recall@3", "recall@5", "mrr", "ndcg@5")
GENERATION_NOT_RUN = (
    "Generation and Ragas: not run. The evaluation is not built yet (backlog P4-04)."
)
KNOWN_BIAS = (
    "Known bias: labelled questions written by the corpus author share its vocabulary and "
    "framing. Treat the numbers as an upper bound for real user phrasing."
)


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return [*lines, ""]


def _f(value: float) -> str:
    return f"{value:.3f}"


def _data(results: dict[str, Any]) -> list[str]:
    data = results["data"]
    rows = [
        [split, str(data[split]["answerable"]), str(data[split]["unanswerable"])]
        for split in ("dev", "test")
    ]
    return [
        "## Data",
        "",
        f"Corpus: {data['documents']} documents, {data['chunks']} chunks.",
        "",
        *_table(["split", "answerable", "unanswerable"], rows),
    ]


def _test_metrics(results: dict[str, Any]) -> list[str]:
    lines = ["## Test retrieval metrics", "", "Answerable test questions only.", ""]
    rows = [
        [embedder, method, *(_f(scores[method][c]) for c in METRIC_COLUMNS)]
        for embedder, scores in results["metrics"]["test"].items()
        for method in METHODS
    ]
    return [*lines, *_table(["embedder", "method", *METRIC_COLUMNS], rows)]


def _choices(results: dict[str, Any]) -> list[str]:
    c = results["choices"]
    dev_rows = [[e, _f(v)] for e, v in c["dev_ndcg5_hybrid_rerank"].items()]
    lines = [
        "## Choices",
        "",
        "Both choices use the dev split only.",
        "",
        *_table(["embedder", "dev nDCG@5 (hybrid_rerank)"], dev_rows),
        f"Chosen embedder: {c['embedder']} ({c['embedder_id']}). Rule: {c['embedder_rule']}.",
        "",
        f"RERANK_MIN_SCORE: {c['rerank_min_score']:.4f}. Rule: {c['threshold_rule']}.",
        "",
    ]
    if c.get("threshold_note"):
        lines.extend([f"Note: {c['threshold_note']}", ""])
    return lines


def _refusal(results: dict[str, Any]) -> list[str]:
    rows = [
        [split, f"{r['kept_answerable']:.1%}", f"{r['refused_unanswerable']:.1%}"]
        for split, r in results["refusal"].items()
    ]
    return [
        "## Refusal at the chosen threshold",
        "",
        *_table(["split", "answerable kept", "unanswerable refused"], rows),
    ]


def _traps(results: dict[str, Any]) -> list[str]:
    rows = [
        [embedder, str(t["questions"]), *(str(t["leaks"][m]) for m in METHODS)]
        for embedder, t in results["version_traps"].items()
    ]
    return [
        "## Version traps",
        "",
        "Version-trap questions that retrieved a superseded POL-DISPUTE v1 chunk (must be 0).",
        "",
        *_table(["embedder", "trap questions", *METHODS], rows),
    ]


def _latency(results: dict[str, Any]) -> list[str]:
    rows = [
        [embedder, method, f"{v[method]['p50_ms']:.1f}", f"{v[method]['p95_ms']:.1f}"]
        for embedder, v in results["latency"].items()
        for method in METHODS
    ]
    return [
        "## Latency",
        "",
        "Single query, after 3 warm-up queries, including query embedding.",
        "",
        *_table(["embedder", "method", "p50 ms", "p95 ms"], rows),
    ]


def _models(results: dict[str, Any]) -> list[str]:
    rows = [[m["name"], m["revision"], m["licence"]] for m in results["models"]]
    return ["## Models", "", *_table(["model", "revision", "licence"], rows)]


def render(results: dict[str, Any]) -> str:
    """Build the whole report; every number comes from `results`."""
    lines = ["# Retrieval comparison (Phase 4)", "", f"Code commit: {results['git_commit']}", ""]
    for section in (_data, _test_metrics, _choices, _refusal, _traps, _latency):
        lines.extend(section(results))
    lines.extend(["## Known bias", "", KNOWN_BIAS, ""])
    lines.extend(_models(results))
    lines.extend(["## Generation and Ragas", "", GENERATION_NOT_RUN, ""])
    return "\n".join(lines)
