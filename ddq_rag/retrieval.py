"""Hybrid search: three rankings of the library fused with Reciprocal Rank Fusion (RRF).

    1. question vectors        - "is this the same question, reworded?"
    2. question+answer vectors - "does this past answer talk about the topic?"
    3. BM25 keywords           - exact terms the embeddings blur ("SOC 1" vs "SOC 2", policy names)

RRF adds 1 / (K + rank) from each ranking, so a record near the top of any list surfaces, and no score scales have to
be calibrated against each other. The cosine similarity of the past *question* is kept separately: it is the number a
reviewer sees ("82% match") and what the answer engine uses to decide between reusing and writing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from ddq_rag.knowledge import KnowledgeBase, Record, tokens

RRF_K = 60
CANDIDATES = 20          # depth of each ranking that takes part in the fusion

_TYPOS = {"complience": "compliance", "secutiry": "security", "privicy": "privacy", "certfication": "certification",
          "encyption": "encryption", "incidnet": "incident"}
_ACRONYMS = {"soc2": "soc 2", "mfa": "mfa multi-factor authentication", "pii": "pii personally identifiable information",
             "mnpi": "mnpi material non-public information", "bcp": "bcp business continuity",
             "dr": "dr disaster recovery", "sso": "sso single sign-on", "phi": "phi protected health information"}


@dataclass(frozen=True)
class Hit:
    record: Record
    question_similarity: float     # cosine similarity of the past question to the query, 0..1
    score: float                   # fused RRF score (only meaningful for ordering)


def prepare_query(text: str, aliases: dict[str, str] | None = None) -> str:
    """Lower-case, fix common typos, map company-name variants to one name, spell out acronyms."""
    query = " " + text.lower().strip() + " "
    for alias, canonical in sorted((aliases or {}).items(), key=lambda kv: -len(kv[0])):
        query = re.sub(rf"(?<![\w.]){re.escape(alias)}(?![\w])", canonical.lower(), query)
    words = [_TYPOS.get(w, w) for w in re.findall(r"[\w.-]+|\S", query)]
    return " ".join(_ACRONYMS.get(w, w) for w in words).strip()


def _ranks(scores: np.ndarray, depth: int) -> dict[int, int]:
    order = np.argsort(-scores, kind="stable")[:depth]
    return {int(i): rank for rank, i in enumerate(order, start=1)}


def search(kb: KnowledgeBase, question: str, k: int = 6, aliases: dict[str, str] | None = None) -> list[Hit]:
    query = prepare_query(question, aliases)
    vector = kb.embedder.encode([query])[0]
    question_sims = kb.question_vectors @ vector
    pair_sims = kb.qa_vectors @ vector
    keyword = np.asarray(kb.bm25.get_scores(tokens(query)), dtype=np.float32)

    fused: dict[int, float] = {}
    for ranking in (_ranks(question_sims, CANDIDATES), _ranks(pair_sims, CANDIDATES), _ranks(keyword, CANDIDATES)):
        for i, rank in ranking.items():
            fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + rank)

    hits = [Hit(kb.records[i], float(max(0.0, question_sims[i])), s) for i, s in fused.items()]
    # Best fused score first; between near-equal scores the newer source wins.
    hits.sort(key=lambda h: (round(h.score, 4), h.record.sort_key), reverse=True)
    return _drop_repeats(hits)[:k]


def _drop_repeats(hits: list[Hit]) -> list[Hit]:
    """The same approved answer is often stored once per questionnaire it was given in: keep the first copy."""
    seen, kept = set(), []
    for hit in hits:
        answer = " ".join(tokens(hit.record.answer))
        # A short answer ("No") means something only together with its question, so it is not merged across questions.
        key = answer[:240] if len(answer) > 40 else answer + "|" + " ".join(tokens(hit.record.question))
        if key not in seen:
            seen.add(key)
            kept.append(hit)
    return kept
