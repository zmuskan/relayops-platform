"""Which code produced a saved result."""

import subprocess
from pathlib import Path


def current_commit(root: Path) -> str:
    """HEAD, marked `-dirty` when uncommitted changes mean HEAD is not the code that ran."""

    def git(*args: str) -> str:
        out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
        return out.stdout.strip()

    return git("rev-parse", "HEAD") + ("-dirty" if git("status", "--porcelain") else "")
