"""HTML for the review screen and the chat sources panel. Pure functions of the results, so they are easy to test."""
from __future__ import annotations

from datetime import date
from html import escape

from ddq_rag.engine import Answer
from ddq_rag.knowledge import Record
from ddq_rag.scanner import Item, ScanResult

ATTENTION, EVERYTHING = "Needs attention", "All answers"

_BADGES = {
    "missing": ("Needs an answer", "red"),
    "signature": ("Signature needed", "red"),
    "date": ("Today's date", "grey"),
}


def badge(item: Item) -> tuple[str, str]:
    if item.status in _BADGES:
        return _BADGES[item.status]
    a = item.answer
    if a.status == "reused":
        return "Approved answer", "green"
    return f"{a.confidence} confidence", {"High": "green", "Medium": "amber"}.get(a.confidence, "red")


STALE_MONTHS = 12


def age(record: Record, today: date | None = None) -> str:
    """How old an approved answer is: "this month", "5 months ago", "14 months ago (check it is still true)"."""
    d = record.date
    if d is None:
        return "date unknown"
    today = today or date.today()
    months = max(0, (today.year - d.year) * 12 + today.month - d.month)
    if months == 0:
        return "this month"
    label = f"{months} month{'s' if months != 1 else ''} ago"
    return label + " (check it is still true)" if months >= STALE_MONTHS else label


def _source_line(record: Record) -> str:
    stale = " stale" if "check" in age(record) else ""
    return f'{escape(record.source or "Unknown source")} <span class="age{stale}">· {escape(age(record))}</span>'


def _copy_button(text: str) -> str:
    """A small Copy button; the text travels in a data attribute so quotes and line breaks survive."""
    return (f'<button class="copy" type="button" data-text="{escape(text, quote=True)}" '
            "onclick=\"navigator.clipboard.writeText(this.dataset.text);this.textContent='Copied';"
            "setTimeout(()=>this.textContent='Copy',1200)\">Copy</button>")


def _evidence(records: list[Record]) -> str:
    blocks = "".join(
        f'<div class="ev"><div class="ev-src">{_source_line(r)}</div>'
        f'<div class="ev-q">{escape(r.question)}</div><div class="ev-a">{escape(r.answer)}</div></div>'
        for r in records)
    label = "Past question and answer" if len(records) == 1 else f"Past questions and answers ({len(records)})"
    return f'<details class="evidence"><summary>{label}</summary>{blocks}</details>'


def card(item: Item) -> str:
    text, tone = badge(item)
    a = item.answer
    where = escape(item.slot.location + (f" · {item.slot.section}" if item.slot.section else ""))
    if item.written:
        body = f'<div class="card-a">{escape(item.written)}</div>'
    elif item.status == "signature":
        body = '<div class="card-a muted">Left for the person signing. Marked REVIEW in the document.</div>'
    else:
        body = '<div class="card-a missing">No approved answer covers this. Marked REVIEW in the document.</div>'
    facts = []
    if a is not None and item.status not in ("signature", "date"):
        facts.append(("Question match", f'<b class="pct">{a.match:.0%}</b> similar to the closest past question'))
        if a.evidence:
            facts.append(("Source", _source_line(a.evidence[0])))
    if item.note:
        facts.append(("Note", escape(item.note)))
    meta = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in facts)
    evidence = _evidence(a.evidence) if a is not None and a.evidence and item.status != "signature" else ""
    copy = _copy_button(item.written) if item.written else ""
    return (f'<article class="card tone-{tone}"><header><span class="where">{where}</span>'
            f'<span class="tags"><span class="badge {tone}">{text}</span>{copy}</span></header>'
            f'<div class="card-q">{escape(item.slot.question)}</div>{body}'
            f'{f"<dl>{meta}</dl>" if meta else ""}{evidence}</article>')


def filter_items(items: list[Item], view: str, query: str = "") -> list[Item]:
    chosen = [i for i in items if i.needs_attention] if view.startswith(ATTENTION) else list(items)
    q = query.strip().lower()
    return [i for i in chosen if not q or q in i.slot.question.lower() or q in i.written.lower()]


def cards(items: list[Item], view: str, query: str = "") -> str:
    chosen = filter_items(items, view, query)
    if not chosen:
        message = ("Nothing needs attention: every question has a high-confidence approved answer."
                   if view.startswith(ATTENTION) and not query else "No questions match the search.")
        return f'<div class="cards empty">{message}</div>'
    return '<div class="cards">' + "".join(card(i) for i in chosen) + "</div>"


def summary(result: ScanResult) -> str:
    total = len(result.items)
    answered = result.count("answered", "check", "date")
    attention = sum(1 for i in result.items if i.needs_attention)
    chips = [("total", total, "questions"), ("ok", answered, "answered"),
             ("warn", result.count("check"), "to double-check"), ("bad", result.count("missing", "signature"), "need a person")]
    html = "".join(f'<span class="chip {c}"><b>{n}</b> {label}</span>' for c, n, label in chips if n or c == "total")
    took = f"{result.seconds:.1f}s" if result.seconds < 10 else f"{result.seconds:.0f}s"
    return (f'<div class="summary">{html}<span class="took">{result.kind} · {took} · '
            f'{attention} to review</span></div>')


def view_choices(result: ScanResult) -> list[str]:
    attention = sum(1 for i in result.items if i.needs_attention)
    return [f"{ATTENTION} ({attention})", f"{EVERYTHING} ({len(result.items)})"]


def sources_panel(answer: Answer | None) -> str:
    if answer is None:
        return '<div class="sources"><h3>Sources</h3><p class="muted">Where each answer comes from appears here.</p></div>'
    if not answer.found:
        return ('<div class="sources"><h3>Sources</h3><p class="muted">No approved answer covers this question. '
                'Add one to the knowledge base and it will be used from then on.</p></div>')
    lead = {"reused": "Approved answer, reused word for word.", "written": "Written from these approved answers."}[answer.status]
    warn = (f'<div class="warn"><b>Check before sending:</b> {escape(", ".join(answer.warnings))} '
            f'is not in the source answers.</div>' if answer.warnings else "")
    rows = "".join(
        f'<div class="ev"><div class="ev-src">{_source_line(r)}</div>'
        f'<div class="ev-q">{escape(r.question)}</div><div class="ev-a">{escape(r.answer)}</div></div>'
        for r in answer.evidence)
    return (f'<div class="sources"><h3>Sources</h3><p class="lead">{lead} '
            f'<span class="pct">{answer.match:.0%}</span> question match · {answer.confidence} confidence</p>'
            f"{warn}{rows}</div>")
