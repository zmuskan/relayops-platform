"""The population must not depend on hash randomisation or process state."""

import os
import subprocess
import sys

SCRIPT = (
    "from relayops.data.fixtures import build_population, dataset_checksum;"
    "print(dataset_checksum(build_population()))"
)


def _checksum_with_hashseed(seed: str) -> str:
    env = {**os.environ, "PYTHONHASHSEED": seed}
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def test_build_is_identical_across_processes() -> None:
    first = _checksum_with_hashseed("1")
    second = _checksum_with_hashseed("2")
    assert len(first) == 64
    assert first == second
