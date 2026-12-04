"""Reading questionnaires (Word, Excel, PDF) and writing answers back into them."""
from __future__ import annotations

from pathlib import Path

from ddq_rag.forms.base import Form, Mark, Slot, Style

SUPPORTED = (".docx", ".xlsx", ".xlsm", ".pdf")


def open_form(path: Path) -> Form:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        from ddq_rag.forms.word import WordForm
        return WordForm(path)
    if suffix in (".xlsx", ".xlsm"):
        from ddq_rag.forms.excel import ExcelForm
        return ExcelForm(path)
    if suffix == ".pdf":
        from ddq_rag.forms.pdf import PdfForm
        return PdfForm(path)
    raise ValueError(f"{suffix or 'This file type'} is not supported. Use {', '.join(SUPPORTED)}.")


__all__ = ["Form", "Mark", "Slot", "Style", "SUPPORTED", "open_form"]
