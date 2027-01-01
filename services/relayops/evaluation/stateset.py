"""Which public multi-turn conversations fit this bank. Run: python tasks.py eval-stateset

The dataset is a retail store's support. A conversation counts as fitting only if a bank would
get the same request and our tools could look into it. The ones that fit are adapted by hand in
`agent_scenarios.json` and name their row; nothing is mapped just to raise the count.
"""

import argparse
import json
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from relayops.core.config import load_ml_settings
from relayops.core.git import current_commit
from relayops.data.pinned import download_pinned, http_get
from relayops.evaluation.agent_report import table
from relayops.evaluation.scenarios import Scenario, load_scenarios

ROOT = Path(__file__).resolve().parents[3]
REPORT_DIR = ROOT / "reports" / "phase8"
DATASET = "stateset/customer-support-multiturn-v1"
LICENCE = "Apache-2.0"
REVISION = "bbc6e1053b313e58b3ca49011d693157fb090faf"
EXPECTED_SHA256 = {
    "train": "6e5231152cbdd00015f59934250bd5329b50bb2c130b7ad9237361ed8df06946",
    "eval": "53a3067aad0b2c2017a473bfeedf1f5e0ccc892243e3a61da48c22882933cc5e",
}
# Words of the expected resolution that single out a template with a counterpart in a bank.
FITS = {
    "unknown charge, possibly fraud": "escalate it to the fraud team, and advise",
    "two charges, both posted": "Confirm the duplicate",
    "two charges, one only an authorisation": "is a pending authorization hold",
}
WHY_NOT = {
    "refund": "Returns and exchanges of goods: a bank has no return window, label or warehouse.",
    "billing": "The shop's own prices, promotions, subscriptions and instalment plans.",
    "shipping": "Parcels, carriers, addresses and import duties.",
    "technical": "Repair and setup of devices.",
    "account": "A shop login, its emails and orders. The bank's tools cannot change a login.",
    "general": "Stock, price matching, gift receipts, loyalty points and bulk orders.",
}

Row = dict[str, Any]


def download(dest: Path, fetch: Callable[[str], bytes] = http_get) -> list[Row]:
    base = f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}"
    files = {name: (f"{base}/{name}.jsonl", digest) for name, digest in EXPECTED_SHA256.items()}
    paths = download_pinned(files, dest, fetch, suffix=".jsonl")
    return [
        json.loads(line)
        for path in paths.values()
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def fit_of(row: Row) -> str | None:
    if row["intent"] != "billing":
        return None
    return next((n for n, words in FITS.items() if words in row["expected_resolution"]), None)


def mapping(rows: Sequence[Row], scenarios: Sequence[Scenario]) -> dict[str, Any]:
    fits = {row["id"]: fit_of(row) for row in rows}
    adapted = {s.stateset_row: s.id for s in scenarios if s.stateset_row is not None}
    wrong = [row for row in adapted if fits.get(row) is None]
    if wrong:
        raise ValueError(f"scenarios adapted from rows that do not fit: {wrong}")
    left_out = Counter(row["intent"] for row in rows if fits[row["id"]] is None)
    return {
        "dataset": DATASET,
        "licence": LICENCE,
        "revision": REVISION,
        "sha256": EXPECTED_SHA256,
        "rows": len(rows),
        "fitting": [
            {
                "template": name,
                "rows": sum(fit == name for fit in fits.values()),
                "scenarios": [s for row, s in adapted.items() if fits[row] == name],
            }
            for name in FITS
        ],
        "not_fitting": [
            {"intent": intent, "rows": n, "reason": WHY_NOT[intent]}
            for intent, n in sorted(left_out.items())
        ],
    }


def render(report: dict[str, Any], commit: str) -> str:
    fitting = sum(f["rows"] for f in report["fitting"])
    return "\n".join(
        [
            "# Stateset conversations: what fits",
            "",
            f"`{report['dataset']}` at `{report['revision']}`, {report['licence']}. "
            f"Commit `{commit}`.",
            "",
            f"{fitting} of {report['rows']} conversations come from a template with a counterpart "
            "in this bank. One conversation of each such template is adapted: dollars became "
            "rupees, the shop became a merchant on the statement, and the expected result comes "
            "from our policies, not from the shop's. The results are in `agent_scenarios.md`.",
            "",
            *table(
                ["Fits", "Rows", "Scenario"],
                [
                    [f["template"], str(f["rows"]), ", ".join(f["scenarios"])]
                    for f in report["fitting"]
                ],
            ),
            *table(
                ["Does not fit", "Rows", "Why"],
                [[n["intent"], str(n["rows"]), n["reason"]] for n in report["not_fitting"]],
            ),
            "The store's agent chats for several turns. Ours asks at most what it needs and then "
            "acts or escalates, so follow-up small talk in these conversations has no counterpart.",
            "",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m relayops.evaluation.stateset")
    parser.add_argument("--report-dir", type=Path, default=REPORT_DIR)
    args = parser.parse_args(argv)
    rows = download(load_ml_settings().data_dir / "stateset")
    report, commit = mapping(rows, load_scenarios()), current_commit(ROOT)
    args.report_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"git_commit": commit} | report, indent=1) + "\n"
    (args.report_dir / "stateset_mapping.json").write_text(text, encoding="utf-8")
    (args.report_dir / "stateset_mapping.md").write_text(render(report, commit), encoding="utf-8")
    print(f"fitting: {sum(f['rows'] for f in report['fitting'])} of {report['rows']} conversations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
