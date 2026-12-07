"""Reason text for "Why?" and the Compare rows: template sentences built from the measured factors."""
from __future__ import annotations

from typing import Any

from . import template


def make_reason(facts: dict[str, Any], lang: str) -> str:
    return template.render(facts, lang)
