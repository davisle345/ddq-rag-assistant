"""Word questionnaires (.docx).

Three table layouts are recognised, which together cover most vendor questionnaires:
    header table    a first row with column titles such as "Question | Yes/No | Response"
    two columns     question on the left, an empty answer cell (or "☐ Yes ☐ No") on the right
    label rows      one cell per row ending in a colon ("Name of person completing this form:"), answered in place
A bold or Heading-styled paragraph above a table is remembered as the section name. Free-text paragraphs outside
tables are not filled (see Limitations in the README).
"""
from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.shared import RGBColor
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from ddq_rag.forms.base import Mark, Slot, Style, classify, looks_like_question, split_yes_no

QUESTION_HEAD = re.compile(r"\b(questions?|requirements?|items?|control)\b", re.IGNORECASE)
YES_NO_HEAD = re.compile(r"\byes\s*/\s*no\b|\by\s*/\s*n\b", re.IGNORECASE)
RESPONSE_HEAD = re.compile(r"\b(response|answer|comments?|explanation|details|evidence)\b", re.IGNORECASE)
REF_HEAD = re.compile(r"^(ref\.?|#|no\.?|id|item|number)$", re.IGNORECASE)
EMPTY_BOX, TICKED_BOX = "\u2610", "\u2612"
BLUE, RED = RGBColor(0x1D, 0x4E, 0xD8), RGBColor(0xC0, 0x1C, 0x28)


def _cells(row) -> list[_Cell]:
    """Distinct cells of a row: a horizontally merged cell appears once, not once per grid column."""
    seen, out = set(), []
    for cell in row.cells:
        if id(cell._tc) not in seen:
            seen.add(id(cell._tc))
            out.append(cell)
    return out


def _is_heading(p: Paragraph) -> bool:
    text = p.text.strip()
    if not text or len(text) > 90:
        return False
    if (p.style is not None and p.style.name.lower().startswith(("heading", "title"))):
        return True
    runs = [r for r in p.runs if r.text.strip()]
    return bool(runs) and all(r.bold for r in runs) and not text.endswith(("?", ":"))


def _first(pattern: re.Pattern, titles: list[str], skip: set[int] = frozenset()) -> int | None:
    return next((i for i, t in enumerate(titles) if i not in skip and pattern.search(t)), None)


class WordForm:
    kind = "Word"
    output_suffix = ".docx"

    def __init__(self, path: Path):
        self.doc = Document(str(path))

    # -- reading ---------------------------------------------------------------------------------------------------
    def slots(self) -> list[Slot]:
        found, section, table_no = [], "", 0
        for block in self.doc.iter_inner_content():
            if isinstance(block, Paragraph):
                if _is_heading(block):
                    section = block.text.strip()
                continue
            table_no += 1
            found.extend(self._table(block, table_no, section))
        return found

    def _table(self, table: Table, number: int, section: str) -> list[Slot]:
        rows = list(table.rows)
        if not rows:
            return []
        titles = [c.text.strip() for c in _cells(rows[0])]
        if any(len(t.split()) > 6 for t in titles):           # long text in the first row: a question, not column titles
            return self._plain_table(rows, number, section)
        yes_col = _first(YES_NO_HEAD, titles)
        response_col = _first(RESPONSE_HEAD, titles, {yes_col} if yes_col is not None else set())
        if len(titles) > 1 and (yes_col is not None or response_col is not None):
            return self._header_table(rows, titles, yes_col, response_col, number, section)
        return self._plain_table(rows, number, section)

    def _header_table(self, rows, titles, yes_col, response_col, number, section) -> list[Slot]:
        question_col = _first(QUESTION_HEAD, titles, {c for c in (yes_col, response_col) if c is not None})
        if question_col is None:
            question_col = 1 if REF_HEAD.match(titles[0]) and len(titles) > 2 else 0
        slots = []
        for row_no, row in enumerate(rows[1:], start=2):
            cells = _cells(row)
            if len(cells) == 1:                                   # a merged row inside the table: a sub-section title
                section = cells[0].text.strip() or section
                continue
            if len(cells) != len(titles):
                continue
            question = cells[question_col].text.strip()
            if not question:
                continue
            where = f"Table {number}, row {row_no}"
            if yes_col is not None:
                if cells[yes_col].text.strip():
                    continue                                      # already answered by a person
                detail = cells[response_col] if response_col is not None else None
                slots.append(Slot(question, "yesno", where, section, ("columns", cells[yes_col], detail)))
            elif not cells[response_col].text.strip():
                slots.append(Slot(question, classify(question), where, section, ("cell", cells[response_col])))
        return slots

    def _plain_table(self, rows, number, section) -> list[Slot]:
        slots = []
        for row_no, row in enumerate(rows, start=1):
            cells = _cells(row)
            where = f"Table {number}, row {row_no}"
            text = cells[0].text.strip()
            if len(cells) == 1:
                if text.endswith(":") or classify(text) != "text":
                    paragraph = next(p for p in cells[0].paragraphs if p.text.strip())
                    slots.append(Slot(text, classify(text), where, section, ("inline", paragraph)))
                elif text:
                    section = text
                continue
            target = cells[1]
            target_text = target.text.strip()
            if not text:
                continue
            if EMPTY_BOX in target_text:
                slots.append(Slot(text, "yesno", where, section, ("boxes", target)))
            elif not target_text and (looks_like_question(text) or len(text.split()) >= 3):
                slots.append(Slot(text, classify(text), where, section, ("cell", target)))
        return slots

    # -- writing ---------------------------------------------------------------------------------------------------
    def write(self, slot: Slot, text: str, mark: Mark, style: Style) -> None:
        how, *where = slot.ref
        if how == "cell":
            self._add(where[0].paragraphs[0], text, mark, style)
        elif how == "inline":
            self._add(where[0], " " + text if not mark.review else " REVIEW", mark, style)
        elif how == "columns":
            status_cell, detail_cell = where
            if mark.review:
                self._add(status_cell.paragraphs[0], "REVIEW", mark, style)
                return
            status, detail = split_yes_no(text)
            if status:
                self._add(status_cell.paragraphs[0], status, mark, style)
            if detail and detail_cell is not None:
                self._add(detail_cell.paragraphs[0], detail, mark, style)
            elif not status:                                       # not a yes/no answer: put it where it fits
                target = detail_cell or status_cell
                self._add(target.paragraphs[0], text, Mark(highlight=True), style)
        elif how == "boxes":
            status, detail = split_yes_no(text)
            if mark.review or not status or not self._tick(where[0], status):
                self._add(where[0].add_paragraph(), "REVIEW" if mark.review else text, mark, style)
            elif detail:
                self._add(where[0].add_paragraph(), detail, mark, style)

    @staticmethod
    def _add(paragraph: Paragraph, text: str, mark: Mark, style: Style) -> None:
        run = paragraph.add_run(text)
        if mark.review:
            run.bold, run.font.color.rgb = True, RED
            return
        run.bold = style.bold
        if style.blue:
            run.font.color.rgb = BLUE
        if mark.highlight:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW

    @staticmethod
    def _tick(cell: _Cell, label: str) -> bool:
        """Turn the ☐ in front of "Yes" (or "No", "N/A") into ☒. Returns False when there is no such box."""
        pattern = re.compile(EMPTY_BOX + r"\s*" + re.escape(label) + r"\b", re.IGNORECASE)
        for paragraph in cell.paragraphs:
            m = pattern.search(paragraph.text)
            if not m:
                continue
            offset = 0
            for run in paragraph.runs:                             # find the run that holds the box character
                if offset <= m.start() < offset + len(run.text):
                    i = m.start() - offset
                    run.text = run.text[:i] + TICKED_BOX + run.text[i + 1:]
                    return True
                offset += len(run.text)
        return False

    def save(self, path: Path) -> Path:
        self.doc.save(str(path))
        return path
