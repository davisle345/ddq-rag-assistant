"""Held-out accuracy test: "what if this questionnaire had never been answered?"

For each questionnaire (Source) in the library, every row from it is hidden, and each of its questions is asked
again using only what the other questionnaires said. The answer is then compared with the approved answer that was
hidden:

    agrees    the answers say the same thing (same Yes/No, and most of the content words overlap)
    differs   an answer was given but it does not match the approved one
    flagged   the tool declined and sent the question to a person

The comparison is a word-overlap score, not a model, so it is cheap, repeatable and conservative: a correct answer
worded very differently counts as "differs". The per-question CSV is there for a person to look through.

    python -m ddq_rag.evaluate                 offline writer (no AWS needed)
    python -m ddq_rag.evaluate --writer auto   Claude on Bedrock when credentials are available
"""
from __future__ import annotations

import argparse
import csv
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ddq_rag.engine import AnswerEngine
from ddq_rag.knowledge import KnowledgeBase, tokens
from ddq_rag.llm import Writer

AGREE_AT = 0.5
_STOP = {"the", "and", "our", "for", "are", "with", "all", "that", "this", "any", "has", "have", "from", "which",
         "we", "is", "a", "an", "of", "to", "in", "on", "by", "or", "be", "as", "it", "at", "us"}
_LEAD = re.compile(r"^\s*(yes|no|n/?a)\b", re.IGNORECASE)


@dataclass
class Result:
    question: str
    source: str
    expected: str
    answer: str
    verdict: str          # agrees | differs | flagged
    overlap: float
    confidence: str
    match: float


def _content(text: str) -> list[str]:
    return [t for t in tokens(text) if t not in _STOP]


def overlap(a: str, b: str) -> float:
    """F1 of the content words two answers share (0..1)."""
    x, y = _content(a), _content(b)
    if not x or not y:
        return 1.0 if not x and not y else 0.0
    common = sum((Counter(x) & Counter(y)).values())
    if not common:
        return 0.0
    precision, recall = common / len(x), common / len(y)
    return 2 * precision * recall / (precision + recall)


def verdict(answer: str, expected: str, found: bool) -> tuple[str, float]:
    if not found:
        return "flagged", 0.0
    score = overlap(answer, expected)
    lead_a, lead_e = _LEAD.match(answer), _LEAD.match(expected)
    if lead_a and lead_e:                                   # a yes/no question: the Yes/No has to agree first
        if lead_a.group(1).lower() != lead_e.group(1).lower():
            return "differs", score
        if len(tokens(expected)) <= 3:                       # the approved answer is just "No": the lead is the answer
            return "agrees", 1.0
    # One answer is the short form of the other ("16" and "We have been in business for 16 years"): same content.
    shorter, longer = sorted((_content(answer), _content(expected)), key=len)
    contained = bool(shorter) and sum((Counter(shorter) & Counter(longer)).values()) / len(shorter) >= 0.9
    return ("agrees" if score >= AGREE_AT or contained else "differs"), score


def run(kb: KnowledgeBase, writer: Writer, founding_year: int | None = None) -> list[Result]:
    results = []
    for source in sorted({r.source for r in kb.records}):
        held_out = kb.without_source(source)
        if not held_out.records:
            continue
        engine = AnswerEngine(held_out, writer, founding_year=founding_year)
        for record in (r for r in kb.records if r.source == source):
            a = engine.answer(record.question)
            v, score = verdict(a.text, record.answer, a.found)
            results.append(Result(record.question, source, record.answer, a.text, v, score, a.confidence, a.match))
    return results


def summary(results: list[Result]) -> str:
    n = len(results)
    if not n:
        return "Nothing to evaluate."
    counts = Counter(r.verdict for r in results)
    answered = counts["agrees"] + counts["differs"]
    lines = [f"Questions asked: {n} (each with its own questionnaire hidden)",
             f"Answered: {answered} ({answered / n:.0%})   flagged for a person: {counts['flagged']} ({counts['flagged'] / n:.0%})"]
    if answered:
        lines.append(f"Of the answers given, agreeing with the approved answer: {counts['agrees']} ({counts['agrees'] / answered:.0%})")
    for level in ("High", "Medium", "Low"):
        group = [r for r in results if r.verdict != "flagged" and r.confidence == level]
        if group:
            agree = sum(r.verdict == "agrees" for r in group)
            lines.append(f"  {level:<6} confidence: {len(group):>3} answers, {agree / len(group):.0%} agree")
    return "\n".join(lines)


def write_csv(results: list[Result], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        out = csv.writer(handle)
        out.writerow(["Hidden questionnaire", "Question", "Approved answer", "Tool's answer", "Verdict", "Word overlap",
                      "Confidence", "Question match"])
        for r in results:
            out.writerow([r.source, r.question, r.expected, r.answer, r.verdict, f"{r.overlap:.2f}", r.confidence,
                          f"{r.match:.0%}"])
    return path


def main() -> None:
    from ddq_rag.config import settings
    from ddq_rag.knowledge import SentenceEmbedder
    from ddq_rag.llm import make_writer

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--writer", default="offline", choices=["offline", "auto", "bedrock"])
    args = parser.parse_args()
    kb = KnowledgeBase.from_csv(settings.knowledge_base, SentenceEmbedder(settings.embedding_model), settings.cache_dir)
    writer = make_writer(args.writer, settings.bedrock_model_id, settings.aws_region, settings.aws_profile,
                         settings.company_short_name)
    results = run(kb, writer, settings.founding_year)
    path = write_csv(results, settings.output_dir / "evaluation.csv")
    print(f"Writer: {writer.label}\n{summary(results)}\nPer-question results: {path}")
    conflicts = kb.conflicts()
    if conflicts:
        print(f"\nThe library answers {len(conflicts)} question(s) in more than one way (newest is used):")
        for group in conflicts:
            print(f"- {group[0].question}")
            for r in group:
                print(f"    {r.source}: {r.answer[:90]}")


if __name__ == "__main__":
    main()
