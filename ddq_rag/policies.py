"""Which policy PDFs to offer beside a chat answer. A topic matches when a keyword is in the question or the answer;
files that are not in the policies folder are skipped. Add topics here."""
from __future__ import annotations

from pathlib import Path

TOPICS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # topic: (keywords, files)
    "soc 2": (("soc 2", "soc2", "soc 1", "soc 3", "audit report"), ("soc2-executive-summary.pdf", "soc2-technical-report.pdf")),
    "information security": (("information security", "infosec", "security policy", "security program"),
                             ("information-security-policy.pdf",)),
    "incident response": (("incident", "breach"), ("incident-response-policy.pdf",)),
    "privacy": (("privacy", "gdpr", "ccpa", "personal data", "retention"), ("privacy-policy.pdf",)),
    "data security": (("encrypt", "data security", "backup", "destruction", "hosting", "recovery"),
                      ("data-security-overview.pdf",)),
    "insider trading": (("insider trading", "mnpi", "material non-public", "code of ethics"), ("insider-trading-policy.pdf",)),
    "hipaa": (("hipaa", "phi", "protected health", "business associate"), ("hipaa-compliance.pdf",)),
}


def related_documents(folder: Path, question: str, answer: str = "") -> list[Path]:
    text = f"{question} {answer}".lower()
    found: list[Path] = []
    for keywords, files in TOPICS.values():
        if any(k in text for k in keywords):
            found.extend(folder / f for f in files if (folder / f).is_file() and folder / f not in found)
    return found
