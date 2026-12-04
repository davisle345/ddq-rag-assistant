import csv

from docx import Document
from openpyxl import Workbook, load_workbook

from ddq_rag.forms import Mark, Style, open_form
from ddq_rag.forms.base import split_yes_no
from ddq_rag.forms.pdf import read_questions
from ddq_rag.scanner import fill_document


def make_docx(path):
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("Company profile").bold = True
    t = doc.add_table(rows=0, cols=2)
    for q in ("Legal name of the company:", "How many years has the company been in business?"):
        t.add_row().cells[0].text = q
    doc.add_paragraph().add_run("Security").bold = True
    t = doc.add_table(rows=1, cols=4)
    for c, title in zip(t.rows[0].cells, ("Ref", "Question", "Yes/No", "Response")):
        c.text = title
    for ref, q in (("1", "Do you have a SOC 2 report?"), ("2", "Do you hold ISO 27001 certification?")):
        cells = t.add_row().cells
        cells[0].text, cells[1].text = ref, q
    t = doc.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "Do you require multi-factor authentication?"
    t.rows[0].cells[1].text = "\u2610 Yes   \u2610 No"
    t = doc.add_table(rows=0, cols=1)
    for label in ("Signature:", "Date:"):
        t.add_row().cells[0].text = label
    doc.save(path)
    return path


def test_word_layouts_are_recognised(tmp_path):
    slots = open_form(make_docx(tmp_path / "q.docx")).slots()
    kinds = [(s.question, s.kind, s.section) for s in slots]
    assert ("Legal name of the company:", "text", "Company profile") in kinds
    assert ("Do you have a SOC 2 report?", "yesno", "Security") in kinds
    assert ("Do you require multi-factor authentication?", "yesno", "Security") in kinds
    assert [k for _, k, _ in kinds][-2:] == ["signature", "date"]


def test_fill_word_document_end_to_end(tmp_path, engine):
    result = fill_document(make_docx(tmp_path / "q.docx"), engine, tmp_path / "out", workers=2)
    by_question = {i.slot.question: i for i in result.items}
    assert by_question["Do you have a SOC 2 report?"].status == "answered"
    assert by_question["Do you hold ISO 27001 certification?"].status == "missing"
    assert by_question["Signature:"].status == "signature"

    text = "\n".join(c.text for t in Document(result.filled_path).tables for r in t.rows for c in r.cells)
    assert "Acme Analytics, Inc." in text
    assert "Type 1 report" in text and "REVIEW" in text
    assert "\u2612 Yes" in text                                  # the Yes box was ticked
    with open(result.review_path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(result.items) and rows[0]["Question match"].endswith("%")


def test_excel_header_detection_and_writing(tmp_path, engine):
    wb = Workbook()
    ws = wb.active
    ws.title = "Security"
    ws.append(["Vendor Security Questionnaire"])
    ws.append(["#", "Question", "Yes/No", "Vendor response"])
    ws.append([1, "Have you had a data breach in the last three years?", None, None])
    ws.append([2, "Do you have a SOC 2 report?", "Yes", "Already answered"])
    wb.save(tmp_path / "q.xlsx")

    slots = open_form(tmp_path / "q.xlsx").slots()
    assert [s.location for s in slots] == ["Security!D3"]
    result = fill_document(tmp_path / "q.xlsx", engine, tmp_path / "out")
    sheet = load_workbook(result.filled_path)["Security"]
    assert sheet["C3"].value == "No" and sheet["D4"].value == "Already answered"


def test_pdf_question_reading():
    lines = ["Vendor questionnaire", "Page 1 of 2", "1. Do you have a documented incident",
             "response plan?", "2) Legal name of the company:", "Please describe your backup process.", "Thank you."]
    assert read_questions(lines) == [("1", "Do you have a documented incident response plan?"),
                                     ("2", "Legal name of the company:"),
                                     ("3", "Please describe your backup process.")]


def test_split_yes_no():
    assert split_yes_no("Yes, we encrypt data.") == ("Yes", "We encrypt data.")
    assert split_yes_no("No") == ("No", "")
    assert split_yes_no("N/A - not applicable to us") == ("N/A", "Not applicable to us")
    assert split_yes_no("Acme Analytics, Inc.") == ("", "Acme Analytics, Inc.")


def test_blue_style_and_review_mark(tmp_path):
    form = open_form(make_docx(tmp_path / "q.docx"))
    first = form.slots()[0]
    form.write(first, "Acme", Mark(highlight=True), Style(bold=False, blue=True))
    run = first.ref[1].paragraphs[0].runs[-1]
    assert run.font.color.rgb is not None and run.font.highlight_color is not None and not run.bold
