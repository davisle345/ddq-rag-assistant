"""Excel questionnaires (.xlsx, .xlsm).

On each sheet, the first 25 rows are searched for a title row with a question column and an answer column (and
optionally a Yes/No column). Every row below it with a question and an empty answer cell becomes a slot. Sheets
without such a title row are left untouched. Macros in .xlsm files are kept.
"""
from __future__ import annotations

import re
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from ddq_rag.forms.base import Mark, Slot, Style, classify, split_yes_no

QUESTION_HEAD = re.compile(r"\b(questions?|requirements?|control|item)\b", re.IGNORECASE)
YES_NO_HEAD = re.compile(r"\byes\s*/\s*no\b|\by\s*/\s*n\b", re.IGNORECASE)
ANSWER_HEAD = re.compile(r"\b(response|answer|comments?|explanation|details|vendor response)\b", re.IGNORECASE)
YELLOW = PatternFill("solid", start_color="FFF3B0", end_color="FFF3B0")


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


class ExcelForm:
    kind = "Excel"

    def __init__(self, path: Path):
        self.output_suffix = path.suffix.lower()
        self.book = load_workbook(str(path), keep_vba=self.output_suffix == ".xlsm")

    def slots(self) -> list[Slot]:
        found = []
        for sheet in self.book.worksheets:
            header = self._header(sheet)
            if header is None:
                continue
            title_row, q_col, yes_col, a_col = header
            section = ""
            for row in range(title_row + 1, sheet.max_row + 1):
                question = _text(sheet.cell(row, q_col).value)
                if not question:
                    continue
                answer_cells = [c for c in (yes_col, a_col) if c is not None]
                cell = sheet.cell(row, q_col)
                if cell.font is not None and cell.font.bold and not question.endswith(("?", ":")) \
                        and len(question.split()) <= 8:
                    section = question                            # a short bold label: a section title, not a question
                    continue
                if any(_text(sheet.cell(row, c).value) for c in answer_cells):
                    continue                                      # already answered
                kind = "yesno" if yes_col is not None else classify(question)
                where = f"{sheet.title}!{sheet.cell(row, a_col or yes_col).coordinate}"
                found.append(Slot(question, kind, where, section, (sheet.title, row, yes_col, a_col)))
        return found

    @staticmethod
    def _header(sheet):
        for row in range(1, min(sheet.max_row, 25) + 1):
            titles = {c: _text(sheet.cell(row, c).value) for c in range(1, sheet.max_column + 1)}
            q = next((c for c, t in titles.items() if QUESTION_HEAD.search(t) and len(t.split()) <= 5), None)
            yes = next((c for c, t in titles.items() if YES_NO_HEAD.search(t) and c != q), None)
            a = next((c for c, t in titles.items() if ANSWER_HEAD.search(t) and c not in (q, yes)), None)
            if q is not None and (a is not None or yes is not None):
                return row, q, yes, a
        return None

    def write(self, slot: Slot, text: str, mark: Mark, style: Style) -> None:
        sheet_name, row, yes_col, a_col = slot.ref
        sheet = self.book[sheet_name]
        if mark.review:
            self._put(sheet.cell(row, yes_col or a_col), "REVIEW", mark, style)
            return
        if yes_col is not None:
            status, detail = split_yes_no(text)
            if status:
                self._put(sheet.cell(row, yes_col), status, mark, style)
                if detail and a_col is not None:
                    self._put(sheet.cell(row, a_col), detail, mark, style)
                return
        self._put(sheet.cell(row, a_col or yes_col), text, mark if a_col else Mark(highlight=True), style)

    @staticmethod
    def _put(cell, value: str, mark: Mark, style: Style) -> None:
        cell.value = value
        if mark.review:
            cell.font = Font(bold=True, color="C01C28")
        else:
            cell.font = Font(bold=style.bold, color="1D4ED8" if style.blue else None)
        if mark.highlight:
            cell.fill = YELLOW
        cell.alignment = Alignment(wrap_text=True, vertical="top")

    def save(self, path: Path) -> Path:
        self.book.save(str(path))
        return path
