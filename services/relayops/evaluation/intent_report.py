"""Turns the classifier's error analysis into JSON, CSV and Markdown. Pure apart from `write`."""

import csv
import json
from pathlib import Path
from typing import Any

from relayops.evaluation.agent_report import table

WEAKEST_SHOWN = 15


def headline(report: dict[str, Any]) -> str:
    test, bank = report["test"]["routing"], report["bank_tickets"]["routing"]
    return (
        f"macro F1 {report['test']['macro_f1']:.4f}; certain and wrong workflow: "
        f"{test['wrong_workflow_certain']} of {test['texts']} test texts, "
        f"{bank['wrong_workflow_certain']} of {bank['texts']} bank tickets"
    )


def _routing_rows(report: dict[str, Any]) -> list[list[str]]:
    test, bank = report["test"]["routing"], report["bank_tickets"]["routing"]
    shares = {"accuracy", "right_workflow", "uncertain", "wrong_among_certain"}
    names = {
        "texts": "Texts",
        "accuracy": "Right intent",
        "right_workflow": "Right workflow",
        "uncertain": "Marked uncertain",
        "wrong_workflow": "Wrong workflow",
        "wrong_workflow_held_back": "… held back as uncertain",
        "wrong_workflow_certain": "… **let through as certain**",
        "wrong_among_certain": "Share of certain answers with a wrong workflow",
    }
    return [
        [text, *(f"{v[key]:.1%}" if key in shares else str(v[key]) for v in (test, bank))]
        for key, text in names.items()
    ]


def _matrix(confusion: dict[str, Any]) -> list[str]:
    names = confusion["workflows"]
    rows = [[n, *map(str, row)] for n, row in zip(names, confusion["counts"], strict=True)]
    return table(["Right ↓ / said →", *names], rows)


def render(r: dict[str, Any]) -> str:
    meta, test, size = r["run"]["classifier"], r["test"], r["class_size"]
    bank = r["bank_tickets"]
    mistakes = [
        [m["intent"], m["taken_for"], f"{m['workflow']} → {m['wrong_workflow']}", str(m["count"])]
        for m in r["certain_mistakes"][:WEAKEST_SHOWN]
    ]
    return "\n".join(
        [
            "# Intent classifier: error analysis",
            "",
            f"Model `{meta['kind']}` `{meta['mlflow_run_id']}`, trained {meta['trained_at'][:10]}, "
            f"threshold {meta['threshold']:.4f}, temperature {meta['temperature']:.4f}. Evaluation "
            f"commit `{r['run']['git_commit']}`. Nothing was retrained. Full 77 × 77 matrix: "
            "[intent_confusion.csv](intent_confusion.csv).",
            "",
            f"BANKING77 test set: macro F1 **{test['macro_f1']:.4f}**, accuracy "
            f"{test['accuracy']:.4f}, calibration error {test['calibration_error']:.4f}. "
            f"Off-topic texts held back: {test['off_topic_rejected']:.1%}.",
            "",
            "## What reaches the rules",
            "",
            "Bank tickets are hand-written in the words of Indian customers (UPI, NEFT, ₹, some "
            "Hindi). Their author also built this system, so they are an indication, not a sample "
            "of real tickets.",
            "",
            *table(["Measure", "BANKING77 test", "Bank tickets"], _routing_rows(r)),
            f"Vague or off-topic tickets marked uncertain: {bank['vague_marked_uncertain']} of "
            f"{bank['vague_texts']}.",
            "",
            "### Bank tickets by intent",
            "",
            *table(
                ["Intent", "Texts", "Right workflow", "Uncertain"],
                [
                    [k, str(v["texts"]), str(v["right_workflow"]), str(v["uncertain"])]
                    for k, v in bank["by_intent"].items()
                ],
            ),
            "Certain mistakes on bank tickets:",
            "",
            *table(
                ["Intent", "Taken for", "Workflow", "Count"],
                [
                    [
                        m["intent"],
                        m["taken_for"],
                        f"{m['workflow']} → {m['wrong_workflow']}",
                        str(m["count"]),
                    ]
                    for m in bank["certain_mistakes"]
                ],
            ),
            "## Workflows, test set",
            "",
            "All answers:",
            "",
            *_matrix(r["workflow_confusion"]),
            "Only the certain ones, which the agent acts on:",
            "",
            *_matrix(r["workflow_confusion_certain"]),
            f"Most frequent certain mistakes (of {len(r['certain_mistakes'])} pairs):",
            "",
            *table(["Intent", "Taken for", "Workflow", "Count"], mistakes),
            f"## Weakest {WEAKEST_SHOWN} of 77 intents",
            "",
            *table(
                ["Intent", "Precision", "Recall", "F1", "Uncertain", "Most often taken for"],
                [
                    [
                        c["intent"],
                        f"{c['precision']:.3f}",
                        f"{c['recall']:.3f}",
                        f"{c['f1']:.3f}",
                        f"{c['uncertain']:.1%}",
                        c["most_often_taken_for"] or "–",
                    ]
                    for c in r["per_class"][:WEAKEST_SHOWN]
                ],
            ),
            "## Calibration",
            "",
            *table(
                ["Confidence from", "Texts", "Mean confidence", "Accuracy"],
                [
                    [
                        f"{b['from']:.1f}",
                        str(b["count"]),
                        f"{b['confidence']:.3f}",
                        f"{b['accuracy']:.3f}",
                    ]
                    for b in r["reliability"]
                ],
            ),
            "## Other thresholds",
            "",
            "Chosen on validation data, measured on test data. The one in use keeps 95%.",
            "",
            *table(
                [
                    "Validation kept",
                    "Threshold",
                    "Test uncertain",
                    "Certain and wrong workflow",
                    "Bank tickets uncertain",
                    "Bank tickets certain and wrong",
                    "Off-topic held back",
                ],
                [
                    [
                        f"{t['val_coverage']:.0%}",
                        f"{t['threshold']:.3f}",
                        f"{t['test_uncertain']:.1%}",
                        str(t["test_wrong_workflow_certain"]),
                        f"{t['bank_uncertain']:.1%}",
                        str(t["bank_wrong_workflow_certain"]),
                        f"{t['off_topic_rejected']:.1%}",
                    ]
                    for t in r["threshold_sweep"]
                ],
            ),
            "## Would more data or balancing help?",
            "",
            f"Training classes hold {size['smallest_class']} to {size['largest_class']} texts. "
            f"Rank correlation of class size with recall: {size['spearman']:.2f} "
            f"(p = {size['p_value']:.2f}).",
            "",
            "A fast stand-in model (frozen embeddings), trained in four ways. The bank tickets "
            "used for training and for measuring are different halves, by the same author.",
            "",
            *table(
                ["Variant", "Training texts", "Val F1", "Test F1", "Right workflow, bank tickets"],
                [
                    [
                        p["name"],
                        str(p["training_texts"]),
                        f"{p['val_macro_f1']:.4f}",
                        f"{p['test_macro_f1']:.4f}",
                        f"{p['bank_right_workflow']} of {p['bank_tickets']}",
                    ]
                    for p in r["pilot"]
                ],
            ),
        ]
    )


def write(report: dict[str, Any], report_dir: Path) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    labels, confusion = report["labels"], report["confusion"]
    with (report_dir / "intent_confusion.csv").open("w", encoding="utf-8", newline="") as file:
        rows = csv.writer(file, lineterminator="\n")
        rows.writerow(["right/said", *labels])
        rows.writerows([name, *row] for name, row in zip(labels, confusion, strict=True))
    saved = {k: v for k, v in report.items() if k not in ("labels", "confusion")}
    text = json.dumps(saved, indent=1, ensure_ascii=False) + "\n"
    (report_dir / "intent_errors.json").write_text(text, encoding="utf-8")
    (report_dir / "intent_errors.md").write_text(render(report), encoding="utf-8")
