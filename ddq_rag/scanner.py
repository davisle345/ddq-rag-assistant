"""Fill a whole questionnaire: find every slot, answer the questions in parallel, write the answers, list what to review.

Writing happens on one thread after all answers are in, so the document is only ever touched by one writer, and the
output keeps the order of the original.
"""
from __future__ import annotations

import csv
import re
import shutil
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from ddq_rag.engine import Answer, AnswerEngine
from ddq_rag.forms import Mark, Slot, Style, open_form

Progress = Callable[[float, str], None]


@dataclass
class Item:
    """One slot and what happened to it: the unit the review screen and the review sheet show."""
    slot: Slot
    answer: Answer | None
    written: str
    status: str            # "answered" | "check" | "missing" | "signature" | "date"
    note: str = ""

    @property
    def needs_attention(self) -> bool:
        return self.status in ("check", "missing", "signature")


@dataclass
class ScanResult:
    source_name: str
    kind: str
    filled_path: Path
    review_path: Path
    items: list[Item] = field(default_factory=list)
    seconds: float = 0.0

    def count(self, *statuses: str) -> int:
        return sum(1 for i in self.items if i.status in statuses)


def _decide(slot: Slot, answer: Answer | None) -> tuple[str, Mark, str, str]:
    """(text to write, how it looks, status, note) for one slot."""
    if slot.kind == "signature":
        return "", Mark(review=True), "signature", "A signature is never filled in automatically"
    if slot.kind == "date":
        return date.today().strftime("%B %d, %Y").replace(" 0", " "), Mark(), "date", "Today's date"
    if answer is None or not answer.found:
        return "", Mark(review=True), "missing", "No approved answer covers this question"
    if answer.warnings:
        return (answer.text, Mark(highlight=True), "check",
                f"Check: {', '.join(answer.warnings)} is not covered by the approved answer used")
    if answer.confidence != "High":
        return (answer.text, Mark(highlight=True), "check",
                "The closest past question is worded differently: check the answer fits")
    return answer.text, Mark(), "answered", "Approved answer reused" if answer.status == "reused" else ""


def output_paths(source: Path, exports_dir: Path, suffix: str) -> tuple[Path, Path]:
    """generated/exports/<run id>/<title> - Completed YYYY-MM-DD.docx (+ the review sheet). One folder per run, so two
    runs never overwrite each other and the downloaded file keeps a clean name."""
    title = re.sub(r"\s*-\s*completed\s+\d{4}-\d{2}-\d{2}$", "", source.stem, flags=re.IGNORECASE)
    run = exports_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    run.mkdir(parents=True, exist_ok=True)
    today = f"{date.today():%Y-%m-%d}"
    return run / f"{title} - Completed {today}{suffix}", run / f"{title} - Review Sheet {today}.csv"


def fill_document(path: Path, engine: AnswerEngine, exports_dir: Path, style: Style = Style(),
                  workers: int = 4, progress: Progress | None = None) -> ScanResult:
    started = time.monotonic()
    report = progress or (lambda fraction, message: None)
    report(0.02, "Reading the document")
    form = open_form(path)
    slots = form.slots()
    if not slots:
        raise ValueError("No questions were found in this document.")

    questions = list(dict.fromkeys(s.question for s in slots if s.kind in ("text", "yesno")))
    answers: dict[str, Answer] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for n, (question, answer) in enumerate(zip(questions, pool.map(engine.answer, questions)), start=1):
            answers[question] = answer
            report(0.05 + 0.85 * n / max(1, len(questions)), f"Answered {n} of {len(questions)} questions")

    report(0.92, "Writing the answers into the document")
    items = []
    for slot in slots:
        answer = answers.get(slot.question)
        text, mark, status, note = _decide(slot, answer)
        form.write(slot, text, mark, style)
        items.append(Item(slot, answer, text, status, note))

    filled, review = output_paths(path, exports_dir, form.output_suffix)
    form.save(filled)
    write_review_sheet(items, review)
    report(1.0, "Done")
    return ScanResult(path.name, form.kind, filled, review, items, time.monotonic() - started)


def write_review_sheet(items: list[Item], path: Path) -> Path:
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        out = csv.writer(handle)
        out.writerow(["Location", "Section", "Question", "Answer written", "Status", "Confidence", "Question match",
                      "Source", "Past question", "Past answer", "Note"])
        for item in items:
            a = item.answer
            first = a.evidence[0] if a and a.evidence else None
            out.writerow([item.slot.location, item.slot.section, item.slot.question, item.written, item.status,
                          a.confidence if a else "", f"{a.match:.0%}" if a else "", first.source if first else "",
                          first.question if first else "", first.answer if first else "", item.note])
    return path


def delete_old_runs(exports_dir: Path, days: int) -> int:
    """Completed questionnaires can hold client data: remove run folders older than `days` (0 keeps everything)."""
    if days <= 0 or not exports_dir.is_dir():
        return 0
    cutoff, removed = datetime.now() - timedelta(days=days), 0
    for run in exports_dir.iterdir():
        stamp = re.match(r"(\d{8})-\d{6}-[0-9a-f]{6}$", run.name)
        if run.is_dir() and stamp and datetime.strptime(stamp.group(1), "%Y%m%d") < cutoff:
            shutil.rmtree(run, ignore_errors=True)
            removed += 1
    return removed
