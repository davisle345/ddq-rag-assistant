"""PDF questionnaires.

A PDF has no answer cells to write into, so its questions are read from the text and the answers come back as a
Word answer sheet: one table with the question number, the question and the answer, in the PDF's order. Scanned
PDFs (images without a text layer) have no text to read and are reported as such.
"""
from __future__ import annotations

import re
from pathlib import Path

import pdfplumber
from docx import Document
from docx.shared import Pt

from ddq_rag.forms.base import Mark, Slot, Style, classify, looks_like_question
from ddq_rag.forms.word import WordForm

_NUMBERED = re.compile(r"^\s*(?:Q\s*)?(\d{1,3}(?:\.\d{1,3})*)[.)]?\s+(\S.*)$", re.IGNORECASE)
_NOISE = re.compile(r"^\s*(page \d+( of \d+)?|confidential|\d+)\s*$", re.IGNORECASE)


def read_questions(lines: list[str]) -> list[tuple[str, str]]:
    """(number, question) pairs. A numbered line starts a question and the lines after it continue it, until the
    question ends in ? or : or the next numbered line begins. Unnumbered lines ending in ? count on their own."""
    found, current_no, current = [], "", []

    def flush():
        text = " ".join(current).strip()
        if text and (looks_like_question(text) or current_no):
            found.append((current_no or str(len(found) + 1), text))

    for line in (l.strip() for l in lines):
        if not line or _NOISE.match(line):
            continue
        m = _NUMBERED.match(line)
        if m:
            flush()
            current_no, current = m.group(1), [m.group(2)]
        elif current and current_no and not " ".join(current).endswith(("?", ":")):
            current.append(line)                                  # a numbered question wrapping onto the next line
        else:
            flush()
            current_no, current = "", [line]
        if " ".join(current).endswith(("?", ":")) or (not current_no and line.endswith(".")):
            flush()
            current_no, current = "", []
    flush()
    return [(n, q) for n, q in found if len(q.split()) >= 2]


class PdfForm:
    kind = "PDF"
    output_suffix = ".docx"

    def __init__(self, path: Path):
        self.name = path.stem
        with pdfplumber.open(str(path)) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        if not text.strip():
            raise ValueError("This PDF has no text layer (it is probably a scan), so its questions cannot be read.")
        self._questions = read_questions(text.splitlines())
        self._sheet = None

    def slots(self) -> list[Slot]:
        return [Slot(q, classify(q), f"Question {n}", "", n) for n, q in self._questions]

    def write(self, slot: Slot, text: str, mark: Mark, style: Style) -> None:
        if self._sheet is None:
            self._start_sheet()
        cells = self._table.add_row().cells
        cells[0].text, cells[1].text = slot.ref, slot.question
        WordForm._add(cells[2].paragraphs[0], "REVIEW" if mark.review else text, mark, style)

    def _start_sheet(self) -> None:
        self._sheet = Document()
        self._sheet.styles["Normal"].font.size = Pt(10)
        self._sheet.add_heading(f"{self.name}: answers", level=1)
        self._sheet.add_paragraph("Answers to the questions in the PDF, in the same order.")
        self._table = self._sheet.add_table(rows=1, cols=3)
        self._table.style = "Table Grid"
        for cell, title in zip(self._table.rows[0].cells, ("No.", "Question", "Answer")):
            cell.text = title

    def save(self, path: Path) -> Path:
        if self._sheet is None:
            self._start_sheet()
        self._sheet.save(str(path))
        return path
