import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ddq_rag.engine import AnswerEngine  # noqa: E402
from ddq_rag.knowledge import HashingEmbedder, KnowledgeBase, Record  # noqa: E402
from ddq_rag.llm import OfflineWriter  # noqa: E402

RECORDS = [
    Record("Q1", "Do you have a SOC 2 report?", "Yes, we have a SOC 2 Type 1 report.", "Granite Peak, Sep 2026"),
    Record("Q2", "Do you have a SOC 2 report?", "Yes, we have a SOC 2 report.", "Northwind, Apr 2024"),
    Record("Q3", "How is data encrypted in transit and at rest?",
           "All data is encrypted in transit using TLS 1.2 or higher and at rest using AES-256.", "Cedar Grove, Jan 2026"),
    Record("Q4", "How many years has the company been in business?", "We have been in business for 14 years.", "Atlas, Mar 2024"),
    Record("Q5", "Have you had a data breach in the last three years?", "No", "Summit, Jun 2026"),
    Record("Q6", "Do you require multi-factor authentication?", "Yes, MFA is required for all employee access.", "Harbor, Oct 2026"),
    Record("Q7", "Legal name of the company:", "Acme Analytics, Inc.", "Northwind, Apr 2025"),
]


@pytest.fixture
def kb():
    return KnowledgeBase(list(RECORDS), HashingEmbedder())


@pytest.fixture
def engine(kb):
    return AnswerEngine(kb, OfflineWriter(), {"acme": "Acme Analytics"}, founding_year=2010)
