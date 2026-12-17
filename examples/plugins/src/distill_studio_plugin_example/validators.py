"""Example validator plugin: ``validate(candidate) -> (passed, reason)``.

A candidate is the read-only mapping described in ``docs/EXTENDING.md``. Keep a
validator cheap, deterministic and free of network access: it runs once per
teacher candidate, inside the synthesis loop.

Register it with the entry point ``distill_studio.validator`` under the name
``min_words`` (see ``pyproject.toml``), or drop a copy at
``<domain_pack>/validators/min_words.py``. The domain-pack file wins when both
exist.
"""

from __future__ import annotations

from typing import Any

MIN_WORDS = 5


def validate(candidate: dict[str, Any]) -> tuple[bool, str]:
    """Accept a candidate whose text has at least :data:`MIN_WORDS` words."""
    text = candidate.get("text")
    words = str(text or "").split()
    if len(words) >= MIN_WORDS:
        return True, ""
    return False, f"text has {len(words)} word(s); at least {MIN_WORDS} are required."
