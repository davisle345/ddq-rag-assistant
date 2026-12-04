"""Checks that run on every written answer, after the model has finished.

The prompt asks the model to stay inside the evidence; this module checks that it did. A claim is a number, a
percentage, an amount, or a named standard. Every claim in the answer must also appear in the evidence it was given.
"""
from __future__ import annotations

import re
from datetime import date

_STANDARDS = re.compile(
    r"\b(SOC\s?[123](?:\s+Type\s+(?:1|2|I|II))?|ISO(?:/IEC)?\s?\d{4,5}|NIST(?:\s+(?:SP\s+)?[\d-]+)?|PCI(?:[\s-]DSS)?|"
    r"HIPAA|HITRUST|GDPR|CCPA|FedRAMP|TLS\s?1\.[0-3]|AES-?\d{3})\b", re.IGNORECASE)
_NUMBERS = re.compile(r"(?<![\w.])\$?\d[\d,]*(?:\.\d+)?%?")
_YEARS_QUESTION = re.compile(r"\b(how (many years|long)|years? (in|of) (business|operation)|been in business|company age)\b",
                             re.IGNORECASE)
_NOT_COMPANY = re.compile(r"experience|employee|staff|retain|retention|contract|insurance|audit", re.IGNORECASE)


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9.]", "", text.lower())


def claims(text: str) -> list[str]:
    """Standards and numbers in a text. Single digits are ignored unless they carry %, $ or a decimal point."""
    found = [m.group(0) for m in _STANDARDS.finditer(text)]
    without_standards = _STANDARDS.sub(" ", text)
    for m in _NUMBERS.finditer(without_standards):
        token = m.group(0).rstrip(".,")
        digits = re.sub(r"\D", "", token)
        if len(digits) >= 2 or any(c in token for c in "%$."):
            found.append(token)
    return list(dict.fromkeys(found))


def missing_terms(question: str, past_question: str) -> list[str]:
    """Specific terms the question asks about that the matched past question never mentions. "Do you have a SOC 2
    Type 2 report?" embeds very close to "Do you have a SOC 2 report?", but the Type 1 answer to the second one is
    not an answer to the first."""
    haystack = _squash(past_question)
    return [c for c in claims(question) if _squash(c) not in haystack]


def unsupported_claims(answer: str, evidence: list[str]) -> list[str]:
    """Claims in the answer that none of the evidence contains (compared without spaces, case or punctuation)."""
    haystack = _squash(" ".join(evidence))
    return [c for c in claims(answer) if _squash(c) not in haystack]


def is_years_in_business(question: str) -> bool:
    return bool(_YEARS_QUESTION.search(question)) and not _NOT_COMPANY.search(question)


def refresh_years(answer: str, question: str, founding_year: int, today: date | None = None) -> str:
    """A stored "15 years" goes stale every January. Rewrite a nearby count to this year's value; leave others alone."""
    if not is_years_in_business(question):
        return answer
    current = (today or date.today()).year - founding_year

    def fix(m: re.Match) -> str:
        old = int(m.group(1))
        return str(current) if 0 < current - old <= 5 else m.group(1)

    updated = re.sub(r"\b(\d{1,2})(?=\+?\s*years?\b)", fix, answer, flags=re.IGNORECASE)
    if re.fullmatch(r"\s*\d{1,2}\+?\s*", updated):                     # the whole answer is just the number
        updated = re.sub(r"(\d{1,2})", fix, updated)
    return updated
