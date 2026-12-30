"""Fences that mark untrusted text inside a prompt."""


def neutralise_fences(text: str) -> str:
    """Neither a document nor a customer may close a fence and pose as something else."""
    return text.replace("<<<", "‹‹‹").replace(">>>", "›››")
