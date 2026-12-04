"""Turns one question into one reviewed-ready answer.

Decision ladder, cheapest first:
    1. REUSE    the library holds this exact question, or one at least 95% similar: return the approved answer as is.
    2. NOTHING  no past question is even 45% similar: say so without calling a model.
    3. REWORD   a past question is a close rewording (82%+): the writer keeps that answer's wording.
    4. COMBINE  otherwise the writer builds an answer from the most relevant excerpts.
Every written answer then goes through the grounding check, and its confidence is set from the match and the check.
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Iterator

from ddq_rag.grounding import missing_terms, refresh_years, unsupported_claims
from ddq_rag.knowledge import KnowledgeBase, Record, normalise
from ddq_rag.llm import Writer, parse_reply, visible_part
from ddq_rag.retrieval import Hit, search

REUSE_AT = 0.95
REWORD_AT = 0.82
RELEVANT_AT = 0.45
MAX_EVIDENCE = 5
NEAR_TIE = 0.05          # past questions this close to the best one count as equally close
HIGH_AT, MEDIUM_AT = 0.85, 0.70


@dataclass
class Answer:
    question: str
    text: str
    status: str                         # "reused" | "written" | "not_found"
    confidence: str                     # "High" | "Medium" | "Low"
    match: float                        # similarity of the closest past question, 0..1
    evidence: list[Record] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)   # claims the evidence does not contain

    @property
    def found(self) -> bool:
        return self.status != "not_found"

    @property
    def needs_review(self) -> bool:
        return not self.found or self.confidence != "High"


def _confidence(match: float, warnings: list[str]) -> str:
    if warnings or match < MEDIUM_AT:
        return "Low"
    return "High" if match >= HIGH_AT else "Medium"


class AnswerEngine:
    def __init__(self, kb: KnowledgeBase, writer: Writer, aliases: dict[str, str] | None = None,
                 founding_year: int | None = None, cache_size: int = 512):
        self.kb, self.writer = kb, writer
        self.aliases = aliases or {}
        self.founding_year = founding_year
        self._cache: OrderedDict[str, Answer] = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()

    # -- public ----------------------------------------------------------------------------------------------------
    def answer(self, question: str) -> Answer:
        result = None
        for item in self.stream(question):
            if isinstance(item, Answer):
                result = item
        return result

    def stream(self, question: str) -> Iterator[str | Answer]:
        """Yields the answer text as it is written (strings), then the finished Answer."""
        key = normalise(question)
        with self._lock:
            cached = self._cache.get(key)
        if cached:
            yield cached
            return
        answer = yield from self._decide(question)
        with self._lock:
            self._cache[key] = answer
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        yield answer

    # -- the ladder ------------------------------------------------------------------------------------------------
    def _decide(self, question: str):
        same = self.kb.same_question(question)
        if same:
            return self._reuse(question, same[0], 1.0)
        hits = search(self.kb, question, k=8, aliases=self.aliases)
        if not hits:
            return Answer(question, "", "not_found", "Low", 0.0)
        # Closest past question, but let the fused ranking (which includes keywords) break near-ties: "information
        # security policy" should prefer the record that says "information security" over one that says "privacy".
        best = max(h.question_similarity for h in hits)
        closest = next(h for h in hits if h.question_similarity >= best - NEAR_TIE)
        gaps = missing_terms(question, closest.record.question)          # e.g. asks about "SOC 2 Type 2", match does not
        if closest.question_similarity >= REUSE_AT and not gaps:
            return self._reuse(question, closest.record, closest.question_similarity)
        if closest.question_similarity < RELEVANT_AT:
            return Answer(question, "", "not_found", "Low", closest.question_similarity, [h.record for h in hits[:2]])

        mode = "reword" if closest.question_similarity >= REWORD_AT else "combine"
        evidence = [closest] + [h for h in hits if h is not closest]
        reply, evidence = yield from self._write(question, evidence[:MAX_EVIDENCE], mode)
        if not reply.found and mode == "reword":                       # the "close" question was really a different one
            reply, evidence = yield from self._write(question, hits[:MAX_EVIDENCE], "combine")
        if not reply.found:
            return Answer(question, "", "not_found", "Low", closest.question_similarity, [h.record for h in evidence[:2]])

        used = [evidence[n - 1].record for n in reply.sources if 0 < n <= len(evidence)] or [evidence[0].record]
        # before the years refresh, so a refreshed count is not reported as unsupported
        warnings = list(dict.fromkeys(gaps + unsupported_claims(reply.text, [h.record.answer for h in evidence])))
        text = self._refresh(reply.text, question)
        return Answer(question, text, "written", _confidence(closest.question_similarity, warnings),
                      closest.question_similarity, used, warnings)

    def _reuse(self, question: str, record: Record, match: float) -> Answer:
        return Answer(question, self._refresh(record.answer, question), "reused", "High", match, [record])

    def _write(self, question: str, evidence: list[Hit], mode: str):
        raw, shown = "", ""
        for piece in self.writer.write(question, evidence, mode):
            raw += piece
            partial = visible_part(raw)
            if partial and partial != shown:
                shown = partial
                yield partial
        return parse_reply(raw), evidence

    def _refresh(self, text: str, question: str) -> str:
        return refresh_years(text, question, self.founding_year) if self.founding_year else text
