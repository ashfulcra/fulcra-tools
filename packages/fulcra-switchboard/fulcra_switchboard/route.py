"""Deterministic routing from `routing.md`, which the operator owns.

Only rule lines are read; everything else in the file is prose for people.
A rule line is a Markdown list item:

    - needs: x-search -> grokbot; fallback: operator
    - needs: code, review -> reviewer-agent; fallback: coder-agent

Rules are tried in file order and the first rule sharing a tag with the
work's `needs` wins. `fallback: operator` means "ask the operator". Work with
no `needs`, or needs no rule covers, is never guessed at: it becomes an ask.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

_NAME = r"[A-Za-z0-9_.:@-]+"
_RULE = re.compile(r"^[-*]\s*needs:\s*(?P<tags>.+?)\s*->\s*(?P<target>" + _NAME + r")"
                   r"\s*(?:;\s*fallback:\s*(?P<fallback>" + _NAME + r"))?\s*$")
_TAG = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")


@dataclass(frozen=True)
class Rule:
    tags: frozenset
    target: str
    fallback: str
    line: int


@dataclass(frozen=True)
class Route:
    target: str
    fallback: str
    rule: Optional[Rule]


def parse(text: str) -> tuple:
    """Return (rules, errors). A line that looks like a rule but doesn't parse is an error."""
    rules, errors = [], []
    for n, line in enumerate((text or "").splitlines(), 1):
        stripped = line.strip()
        if not re.match(r"^[-*]\s*needs:", stripped):
            continue
        m = _RULE.match(stripped)
        if not m:
            errors.append(f"line {n}: unparseable rule: {stripped[:80]}")
            continue
        tags = frozenset(t.strip().lower() for t in m.group("tags").split(",") if t.strip())
        if not tags or not all(_TAG.match(t) for t in tags):
            errors.append(f"line {n}: bad tag list: {m.group('tags')[:80]}")
            continue
        rules.append(Rule(tags=tags, target=m.group("target"),
                          fallback=m.group("fallback") or "operator", line=n))
    return rules, errors


def route(needs, rules: list) -> Optional[Route]:
    wanted = {t.lower() for t in needs}
    if not wanted:
        return None
    for rule in rules:
        if rule.tags & wanted:
            return Route(target=rule.target, fallback=rule.fallback, rule=rule)
    return None
