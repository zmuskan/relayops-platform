"""Load policy documents: Markdown with YAML front matter, sections at `##` headings.

Front matter keys (all required): source_id, version, title, effective_date,
superseded_by_version (null for the current version), summary. Text before the first
`##` heading is ignored (it is the document title line).
"""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

REQUIRED_KEYS = (
    "source_id",
    "version",
    "title",
    "effective_date",
    "superseded_by_version",
    "summary",
)

# Headings go into the prompt's excerpt markers, which these characters could break.
UNSAFE_HEADING_CHARS = frozenset('<>"')


class DocumentError(Exception):
    """A policy document is malformed."""


@dataclass(frozen=True)
class Section:
    heading: str
    text: str


@dataclass(frozen=True)
class PolicyDocument:
    source_id: str
    version: int
    title: str
    effective_date: date
    superseded_by_version: int | None
    summary: str
    sections: tuple[Section, ...]

    def full_text(self) -> str:
        return "\n\n".join(f"{s.heading}\n{s.text}" for s in self.sections)


def _split_front_matter(raw: str, path: Path) -> tuple[dict[str, object], str]:
    if not raw.startswith("---\n"):
        raise DocumentError(f"{path.name}: missing front matter")
    end = raw.find("\n---\n", 4)
    if end == -1:
        raise DocumentError(f"{path.name}: unterminated front matter")
    try:
        meta = yaml.safe_load(raw[4:end])
    except yaml.YAMLError as exc:
        raise DocumentError(f"{path.name}: front matter is not valid YAML") from exc
    if not isinstance(meta, dict):
        raise DocumentError(f"{path.name}: front matter is not a mapping")
    missing = [k for k in REQUIRED_KEYS if k not in meta]
    if missing:
        raise DocumentError(f"{path.name}: missing front matter keys {missing}")
    return meta, raw[end + len("\n---\n") :]


def _sections(body: str, path: Path) -> tuple[Section, ...]:
    sections: list[Section] = []
    heading: str | None = None
    lines: list[str] = []
    for line in body.splitlines():
        if line.startswith("## "):
            if heading is not None:
                sections.append(Section(heading, "\n".join(lines).strip()))
            heading, lines = line[3:].strip(), []
            if UNSAFE_HEADING_CHARS.intersection(heading):
                raise DocumentError(f'{path.name}: heading must not contain any of < > "')
        elif heading is not None:
            lines.append(line)
    if heading is not None:
        sections.append(Section(heading, "\n".join(lines).strip()))
    return tuple(s for s in sections if s.text)


def _positive_int(value: object, key: str, path: Path) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise DocumentError(f"{path.name}: {key} must be a whole number of at least 1")
    return value


def check_corpus(documents: list[PolicyDocument]) -> None:
    """Refuse a corpus that would leave a policy ambiguous or silently missing."""
    if not documents:
        raise DocumentError("no policy documents to ingest; existing knowledge is kept")
    empty = [f"{d.source_id} v{d.version}" for d in documents if not d.sections]
    if empty:
        raise DocumentError(f"no `##` sections with text in {', '.join(empty)}")
    current = Counter(d.source_id for d in documents if d.superseded_by_version is None)
    ambiguous = sorted(source for source, versions in current.items() if versions > 1)
    if ambiguous:
        raise DocumentError(f"more than one current version of {', '.join(ambiguous)}")


def load_document(path: Path) -> PolicyDocument:
    raw = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    meta, body = _split_front_matter(raw, path)
    effective = meta["effective_date"]
    if not isinstance(effective, date):
        raise DocumentError(f"{path.name}: effective_date must be YYYY-MM-DD")
    superseded = meta["superseded_by_version"]
    return PolicyDocument(
        source_id=str(meta["source_id"]),
        version=_positive_int(meta["version"], "version", path),
        title=str(meta["title"]),
        effective_date=effective,
        superseded_by_version=(
            None if superseded is None else _positive_int(superseded, "superseded_by_version", path)
        ),
        summary=str(meta["summary"]).strip(),
        sections=_sections(body, path),
    )


def load_documents(directory: Path, only: str | None = None) -> list[PolicyDocument]:
    """All `*.md` documents in `directory` (or just `only`), sorted by file name."""
    paths = [directory / only] if only else sorted(directory.glob("*.md"))
    return [load_document(p) for p in paths]
