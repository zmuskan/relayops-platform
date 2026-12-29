from typing import Any

from relayops.rag.report import render


def _results(llm_status: str = "pending") -> dict[str, Any]:
    metrics = {"recall@1": 0.5, "recall@3": 0.7, "recall@5": 0.8, "mrr": 0.6, "ndcg@5": 0.65}
    methods = ("vector", "bm25", "hybrid", "hybrid_rerank")
    by_method = {m: dict(metrics) for m in methods}
    latency = {m: {"p50_ms": 12.0, "p95_ms": 30.0} for m in methods}
    return {
        "git_commit": "abc123",
        "data": {
            "dev": {"answerable": 20, "unanswerable": 4},
            "test": {"answerable": 26, "unanswerable": 6},
            "documents": 5,
            "chunks": 40,
        },
        "metrics": {
            "dev": {"minilm": by_method, "bge": by_method},
            "test": {"minilm": by_method, "bge": by_method},
        },
        "choices": {
            "embedder": "minilm",
            "embedder_id": "minilm@1",
            "embedder_rule": "highest dev nDCG@5; ties go to minilm",
            "dev_ndcg5_hybrid_rerank": {"minilm": 0.65, "bge": 0.66},
            "rerank_min_score": -1.5,
            "threshold_rule": "max refusal with >= 95% kept",
            "threshold_note": None,
        },
        "refusal": {
            "dev": {"kept_answerable": 0.95, "refused_unanswerable": 0.75},
            "test": {"kept_answerable": 0.9, "refused_unanswerable": 0.5},
        },
        "version_traps": {
            "minilm": {"questions": 3, "leaks": {m: 0 for m in methods}},
            "bge": {"questions": 3, "leaks": {m: 0 for m in methods}},
        },
        "latency": {"minilm": latency, "bge": latency},
        "models": [{"name": "m", "revision": "r", "licence": "Apache-2.0"}],
        "llm": {"status": llm_status},
    }


def test_render_includes_every_section() -> None:
    text = render(_results())

    for heading in (
        "## Data",
        "## Test retrieval metrics",
        "## Choices",
        "## Refusal",
        "## Version traps",
        "## Latency",
        "## Known bias",
        "## Models",
        "## Generation and Ragas",
    ):
        assert heading in text
    assert "questions written by the corpus author" in text


def test_report_marks_pending_llm_section_without_key() -> None:
    assert "Generation and Ragas: pending (no OPENAI_API_KEY)" in render(_results("pending"))


def test_render_says_key_available_but_not_run() -> None:
    text = render(_results("available_not_run"))

    assert "OPENAI_API_KEY is available" in text
    assert "pending (no OPENAI_API_KEY)" not in text
