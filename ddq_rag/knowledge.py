"""The library of approved answers, and the vectors and keyword index built from it.

The library is a CSV with ID, Question, Response and Source columns. Source reads "Requester, Mon YYYY"; its date is
how the newest answer wins when two disagree.
"""
from __future__ import annotations

import csv
import hashlib
import re
import threading
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Protocol, Sequence

import numpy as np
from rank_bm25 import BM25Okapi

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_SOURCE_DATE = re.compile(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{4})\b")
_TOKEN = re.compile(r"[a-z0-9]+")


def parse_source_date(source: str) -> date | None:
    """"Northwind Capital, Apr 2025" -> date(2025, 4, 1)."""
    for month, year in _SOURCE_DATE.findall(source or ""):
        if month.lower() in _MONTHS:
            return date(int(year), _MONTHS[month.lower()], 1)
    return None


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def normalise(text: str) -> str:
    """Case and punctuation removed: two questions that normalise the same are the same question."""
    return " ".join(tokens(text))


@dataclass(frozen=True)
class Record:
    id: str
    question: str
    answer: str
    source: str

    @property
    def date(self) -> date | None:
        return parse_source_date(self.source)

    @property
    def sort_key(self) -> tuple:
        """Newest first; undated records last."""
        d = self.date
        return (d is not None, d or date.min)


class Embedder(Protocol):
    name: str

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """Unit-length float32 vectors, one row per text."""


class SentenceEmbedder:
    """Sentence-Transformers on the CPU. The model is loaded on first use, so importing this module is cheap."""

    def __init__(self, model_name: str):
        self.name = model_name
        self._model = None
        self._lock = threading.Lock()

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        with self._lock:                  # loading the model from two threads at once corrupts it, so only one loads
            if self._model is None:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(self.name, device="cpu")
        vectors = self._model.encode(list(texts), batch_size=64, normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32)


class HashingEmbedder:
    """A dependency-free stand-in (bag of hashed words and word pairs). Used by the tests; not for real use."""

    name = "hashing-512"

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        out = np.zeros((len(texts), 512), dtype=np.float32)
        for row, text in enumerate(texts):
            words = tokens(text)
            for feature in words + [a + "_" + b for a, b in zip(words, words[1:])]:
                out[row, int(hashlib.md5(feature.encode()).hexdigest(), 16) % 512] += 1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


def read_records(path: Path) -> list[Record]:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = {"Question", "Response", "Source"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path.name} is missing the column(s): {', '.join(sorted(missing))}")
        records = []
        for n, row in enumerate(reader, start=1):
            question, answer = (row.get("Question") or "").strip(), (row.get("Response") or "").strip()
            if question and answer:
                records.append(Record(id=(row.get("ID") or f"R{n:04d}").strip(), question=question, answer=answer,
                                      source=(row.get("Source") or "").strip()))
    if not records:
        raise ValueError(f"{path.name} has no rows with both a question and a response")
    return records


class KnowledgeBase:
    """Three indexes over the same records: question vectors, question+answer vectors, and BM25 keywords."""

    def __init__(self, records: list[Record], embedder: Embedder, cache_dir: Path | None = None,
                 vectors: tuple[np.ndarray, np.ndarray] | None = None):
        self.records = records
        self.embedder = embedder
        self.question_vectors, self.qa_vectors = vectors if vectors is not None else self._vectors(cache_dir)
        self.bm25 = BM25Okapi([tokens(f"{r.question} {r.answer}") for r in records])
        self._by_question: dict[str, list[int]] = {}
        for i, r in enumerate(records):
            self._by_question.setdefault(normalise(r.question), []).append(i)

    @classmethod
    def from_csv(cls, path: Path, embedder: Embedder, cache_dir: Path | None = None) -> "KnowledgeBase":
        return cls(read_records(path), embedder, cache_dir)

    def __len__(self) -> int:
        return len(self.records)

    @property
    def latest_date(self) -> date | None:
        dates = [r.date for r in self.records if r.date]
        return max(dates) if dates else None

    def without_source(self, source: str) -> "KnowledgeBase":
        """The same library with every record from one questionnaire removed. Reuses the vectors already computed,
        so the evaluation can hide a questionnaire hundreds of times without embedding anything again."""
        keep = [i for i, r in enumerate(self.records) if r.source != source]
        return KnowledgeBase([self.records[i] for i in keep], self.embedder,
                             vectors=(self.question_vectors[keep], self.qa_vectors[keep]))

    def conflicts(self) -> list[list[Record]]:
        """Questions asked word for word more than once but answered differently: the "answers drift" problem.
        The newest answer wins when the tool answers, but a person should decide which one is right."""
        groups = []
        for indices in self._by_question.values():
            answers = {normalise(self.records[i].answer) for i in indices}
            if len(answers) > 1:
                groups.append(sorted((self.records[i] for i in indices), key=lambda r: r.sort_key, reverse=True))
        return groups

    def same_question(self, question: str) -> list[Record]:
        """Records whose question is word-for-word this one, newest first."""
        found = [self.records[i] for i in self._by_question.get(normalise(question), [])]
        return sorted(found, key=lambda r: r.sort_key, reverse=True)

    def _vectors(self, cache_dir: Path | None) -> tuple[np.ndarray, np.ndarray]:
        questions = [r.question for r in self.records]
        pairs = [f"{r.question}\n{r.answer}" for r in self.records]
        digest = hashlib.sha256("\x1f".join([self.embedder.name, *pairs]).encode()).hexdigest()[:16]
        cache = cache_dir / f"vectors-{digest}.npz" if cache_dir else None
        if cache and cache.exists():
            with np.load(cache) as saved:
                return saved["questions"], saved["pairs"]
        vectors = self.embedder.encode(questions), self.embedder.encode(pairs)
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            for old in cache.parent.glob("vectors-*.npz"):
                old.unlink(missing_ok=True)
            np.savez(cache, questions=vectors[0], pairs=vectors[1])
        return vectors
