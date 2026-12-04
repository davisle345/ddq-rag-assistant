"""What every document format provides: a list of places to answer, and a way to write into them."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

SIGNATURE = re.compile(r"\bsignature\b|\bsign here\b", re.IGNORECASE)
DATE_ONLY = re.compile(r"^\s*(today'?s\s+)?date(\s+(signed|completed|of completion))?\s*[:?]?\s*$", re.IGNORECASE)
_YES_NO = re.compile(r"^\s*(yes|no|n/?a|not applicable)\b[\s,.;:\u2013\u2014-]*", re.IGNORECASE)


@dataclass
class Slot:
    """One place in a document where one answer goes."""
    question: str
    kind: str              # "text" | "yesno" | "signature" | "date"
    location: str          # shown to the reviewer: "Table 2, row 4" or "Security!C7"
    section: str = ""
    ref: Any = None        # format-specific handle used when writing


@dataclass(frozen=True)
class Style:
    bold: bool = True
    blue: bool = False


@dataclass(frozen=True)
class Mark:
    """How one written value should look."""
    highlight: bool = False      # yellow: a person should double-check it
    review: bool = False         # red REVIEW text: a person must write it


class Form(Protocol):
    kind: str                    # "Word" | "Excel" | "PDF"
    output_suffix: str

    def slots(self) -> list[Slot]: ...

    def write(self, slot: Slot, text: str, mark: Mark, style: Style) -> None: ...

    def save(self, path: Path) -> Path: ...


def classify(text: str) -> str:
    if SIGNATURE.search(text):
        return "signature"
    if DATE_ONLY.match(text):
        return "date"
    return "text"


def split_yes_no(answer: str) -> tuple[str, str]:
    """"Yes, we encrypt data at rest." -> ("Yes", "We encrypt data at rest.")  A non yes/no answer -> ("", answer)."""
    m = _YES_NO.match(answer)
    if not m:
        return "", answer.strip()
    word = m.group(1).lower()
    status = "N/A" if word.startswith(("n/", "na", "not")) else word.capitalize()
    rest = answer[m.end():].strip()
    return status, (rest[:1].upper() + rest[1:]) if rest else ""


def looks_like_question(text: str) -> bool:
    """A line a respondent is expected to answer: ends with ? or :, or is a short imperative such as "Describe ..."."""
    t = text.strip()
    if len(t) < 4 or len(t) > 600:
        return False
    return t.endswith(("?", ":")) or bool(re.match(r"(please\s+)?(describe|provide|list|explain|identify|state)\b", t, re.I))
