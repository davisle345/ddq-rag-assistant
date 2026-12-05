"""DDQ RAG Assistant: the web app (Gradio). Run `python app.py` and open http://127.0.0.1:7860.

Two views share one answer engine:
    Document Scanner  upload a whole questionnaire, get it back filled in, review only what needs a person
    Chat              ask one question, see the approved answers it came from
"""
from __future__ import annotations

import base64
from html import escape
from pathlib import Path

import gradio as gr

from ddq_rag import ui
from ddq_rag.config import ROOT, settings
from ddq_rag.engine import AnswerEngine
from ddq_rag.forms import SUPPORTED, Style
from ddq_rag.knowledge import KnowledgeBase, SentenceEmbedder
from ddq_rag.llm import make_writer
from ddq_rag.policies import related_documents
from ddq_rag.scanner import delete_old_runs, fill_document
from ddq_rag.usage import UsageLog

SUGGESTIONS = [
    ("Do you have a SOC 2 report?", "Compliance"),
    ("How is customer data encrypted?", "Security"),
    ("Do you have an incident response plan?", "Incidents"),
    ("What is your data retention policy?", "Privacy"),
]
BOLD, BLUE = "Bold", "Blue text"
# The same mark is drawn in docs/images/scanner-demo.svg; change both together.
LOGO = ('<svg class="mark" viewBox="0 0 24 24" aria-hidden="true"><defs><linearGradient id="mark-fill" x1="0" y1="0" '
        'x2="1" y2="1"><stop offset="0" stop-color="#2cc8b6"/><stop offset="1" stop-color="#3b82f6"/></linearGradient>'
        '</defs><rect width="24" height="24" rx="7" fill="url(#mark-fill)"/><path d="M7 12.5l3.3 3.3L17 9" fill="none" '
        'stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>')
INTRO = ('<div class="intro {cls}"><h1>Fill a whole <em>questionnaire</em></h1><p>Upload it as the requester sent it. '
         'Every question is answered from approved past answers and written into the same file. Anything uncertain '
         'is flagged for you to review.</p></div>')
STEPS = ('<ol class="steps"><li><b>Upload</b><span>Word, Excel or PDF, exactly as it was sent</span></li>'
         '<li><b>Fill</b><span>Answers come from the approved library</span></li>'
         '<li><b>Review</b><span>Check the flagged ones, then download</span></li></ol>')
HERO = ('<div class="intro center"><h1>Ask the <em>approved-answer</em> library</h1><p>Answers come from '
        'questionnaires the team has already sent, with the source next to each one.</p></div>')
HINT = '<p class="hint">Answers are drafted from approved past answers. Check the sources before you send one.</p>'
THINKING = '<span class="thinking"><i></i><i></i><i></i>Searching approved answers</span>'


def build_engine() -> AnswerEngine:
    kb = KnowledgeBase.from_csv(settings.knowledge_base, SentenceEmbedder(settings.embedding_model), settings.cache_dir)
    writer = make_writer(settings.llm_provider, settings.bedrock_model_id, settings.aws_region, settings.aws_profile,
                         settings.company_short_name)
    return AnswerEngine(kb, writer, settings.aliases, settings.founding_year)


def signed_in_user(request: gr.Request | None) -> str:
    """The email the sign-in proxy passes on. Trustworthy only because the app listens on 127.0.0.1 behind the proxy."""
    try:
        return (request.headers.get("x-forwarded-email") or "").strip().lower()
    except AttributeError:
        return ""


def page_css() -> str:
    css = (ROOT / "assets" / "style.css").read_text(encoding="utf-8")
    font = ROOT / "assets" / "fonts" / "InterVariable.woff2"
    if font.is_file():                                         # embedded, so the page needs no font download
        data = base64.b64encode(font.read_bytes()).decode()
        css = ('@font-face{font-family:"Inter";font-weight:100 900;font-display:swap;'
               f'src:url(data:font/woff2;base64,{data}) format("woff2");}}\n') + css
    return css


def create_app(engine: AnswerEngine, log: UsageLog) -> gr.Blocks:
    kb = engine.kb
    latest = kb.latest_date.strftime("%b %Y") if kb.latest_date else "n/a"
    status_line = (f'<div class="status"><span>{len(kb):,} approved answers · updated {latest}</span>'
                   f'<span class="writer"><i></i>{escape(engine.writer.label)}</span></div>')
    theme = gr.themes.Base(primary_hue="teal", neutral_hue="slate", font=[gr.themes.Font("Inter"), "system-ui", "sans-serif"])

    with gr.Blocks(title="DDQ RAG Assistant", css=page_css(), theme=theme, fill_width=True) as demo:
        with gr.Row(elem_id="top"):
            gr.HTML(f'<div class="brand">{LOGO}<b>DDQ</b><span class="pill">RAG</span>'
                    f'<small>for {escape(settings.company_short_name)}</small></div>')
            to_chat = gr.Button("Chat", elem_classes=["tab", "on"])
            to_scan = gr.Button("Document Scanner", elem_classes=["tab"])
            gr.HTML(status_line, elem_classes=["status-wrap"])
            new_chat = gr.Button("+ New chat", elem_classes=["new-chat"])

        # ---------------------------------------------------------------- Document Scanner
        with gr.Column(visible=False, elem_id="scan") as scan_view:
            with gr.Row(equal_height=False, elem_classes=["scan-grid"]):
                with gr.Column(scale=4, min_width=320, elem_classes=["scan-left"]):
                    intro = gr.HTML(INTRO.format(cls="center"))
                    upload = gr.File(file_types=list(SUPPORTED), show_label=False, height=150, elem_classes=["drop"])
                    look = gr.CheckboxGroup([BOLD, BLUE], value=[BOLD], label="Answer style", elem_classes=["pills"])
                    run = gr.Button("Fill questionnaire", variant="primary", elem_classes=["go"])
                    status = gr.Markdown(elem_classes=["run-status"])
                    steps = gr.HTML(STEPS)
                with gr.Column(scale=7, visible=False, elem_classes=["scan-right"]) as results:
                    with gr.Row(elem_classes=["downloads"]):
                        get_filled = gr.DownloadButton("Download completed file", variant="primary", elem_classes=["dl"])
                        get_review = gr.DownloadButton("Download review sheet (.csv)", elem_classes=["dl", "quiet"])
                    summary = gr.HTML()
                    with gr.Row(elem_classes=["filters"]):
                        view = gr.Radio(show_label=False, container=False, elem_classes=["segmented"])
                        query = gr.Textbox(placeholder="Search questions and answers", show_label=False,
                                           container=False, elem_classes=["search"])
                    listing = gr.HTML()
            items = gr.State([])

        def process(file, style_choice, progress=gr.Progress(), request: gr.Request = None):
            def only(message=None, downloads=None):
                """Change the status line (and lock or unlock the downloads); leave everything else as it is."""
                lock = gr.skip() if downloads is None else gr.update(interactive=downloads)
                return (gr.skip(), gr.skip() if message is None else message, gr.skip(), gr.skip(), lock, lock,
                        *(gr.skip() for _ in range(5)))

            if file is None:
                yield only("Choose a questionnaire first.")
                return
            yield only("", downloads=False)                       # no one downloads the previous run's file by mistake
            try:
                result = fill_document(Path(file), engine, settings.exports_dir,
                                       Style(bold=BOLD in (style_choice or []), blue=BLUE in (style_choice or [])),
                                       settings.workers, lambda f, m: progress(f, desc=m))
            except ValueError as problem:
                yield only(f"**{problem}**", downloads=True)
                return
            user = signed_in_user(request)
            for item in result.items:
                a = item.answer
                log.record("scanner", item.slot.question, item.status, a.confidence if a else "", a.match if a else None,
                           result.source_name, user)
            choices = ui.view_choices(result)
            first = choices[0] if any(i.needs_attention for i in result.items) else choices[1]
            yield (INTRO.format(cls="compact"), "", gr.update(visible=True), gr.update(visible=False),
                   gr.update(value=str(result.filled_path), label=f"Download completed {result.kind} file"
                             if result.kind != "PDF" else "Download answer sheet (.docx)", interactive=True),
                   gr.update(value=str(result.review_path), interactive=True),
                   ui.summary(result), gr.update(choices=choices, value=first), "", ui.cards(result.items, first),
                   result.items)

        run.click(process, [upload, look],
                  [intro, status, results, steps, get_filled, get_review, summary, view, query, listing, items],
                  show_progress_on=[status])
        view.input(lambda v, q, i: ui.cards(i, v, q), [view, query, items], listing, show_progress="hidden")
        query.input(lambda v, q, i: ui.cards(i, v, q), [view, query, items], listing, show_progress="hidden")

        # ---------------------------------------------------------------- Chat
        with gr.Column(visible=True, elem_id="chat") as chat_view:
            with gr.Row(equal_height=False, elem_classes=["chat-grid"]):
                with gr.Column(scale=7, elem_classes=["chat-main"]):
                    hero = gr.HTML(HERO)
                    conversation = gr.Chatbot(type="messages", visible=False, show_label=False, height="60vh",
                                              show_copy_button=True, elem_classes=["conversation"])
                    with gr.Row(elem_classes=["composer"]):
                        message = gr.Textbox(placeholder="Ask a due diligence question, e.g. Do you encrypt data "
                                             "at rest?", show_label=False, container=False, scale=9, autofocus=True)
                        send = gr.Button("↑", variant="primary", scale=0, min_width=40, elem_classes=["send"])
                    gr.HTML(HINT)
                    with gr.Column(elem_classes=["try"]) as suggestions:
                        gr.HTML('<p class="try-label">Try asking</p>')
                        with gr.Row(elem_classes=["suggestions"]):
                            prompts = [gr.Button(q, elem_classes=["suggestion"]) for q, _ in SUGGESTIONS]
                with gr.Column(scale=4, visible=False, elem_classes=["side"]) as side:
                    sources = gr.HTML(ui.sources_panel(None))
                    documents = gr.File(label="Related policy documents", file_count="multiple", interactive=False,
                                        visible=False)

        def ask(text, history, request: gr.Request = None):
            history = list(history or [])
            text = (text or "").strip()
            if not text:
                yield gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip()
                return
            history += [{"role": "user", "content": text}, {"role": "assistant", "content": THINKING}]
            shown = gr.update(value=history, visible=True)
            yield "", shown, gr.update(visible=False), gr.update(visible=False), gr.update(visible=True), gr.skip(), gr.skip()
            answer = None
            for piece in engine.stream(text):
                if isinstance(piece, str):
                    history[-1] = {"role": "assistant", "content": piece}
                    yield gr.skip(), history, gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip()
                else:
                    answer = piece
            reply = answer.text if answer.found else ("I couldn't find an approved answer for that. It has been "
                                                      "logged as a gap for the knowledge base.")
            history[-1] = {"role": "assistant", "content": reply}
            log.record("chat", text, answer.status, answer.confidence, answer.match, user=signed_in_user(request))
            docs = [str(p) for p in related_documents(settings.policies_dir, text, answer.text)] if answer.found else []
            yield (gr.skip(), history, gr.skip(), gr.skip(), gr.skip(), ui.sources_panel(answer),
                   gr.update(value=docs or None, visible=bool(docs)))

        chat_out = [message, conversation, hero, suggestions, side, sources, documents]
        send.click(ask, [message, conversation], chat_out, show_progress="hidden")
        message.submit(ask, [message, conversation], chat_out, show_progress="hidden")
        def start_over():
            """Back to the intro and the suggested questions."""
            return ("", gr.update(value=[], visible=False), gr.update(visible=True), gr.update(visible=True),
                    gr.update(visible=False), ui.sources_panel(None), gr.update(value=None, visible=False))

        conversation.clear(start_over, None, chat_out, show_progress="hidden")       # the chat's own trash icon
        new_chat.click(start_over, None, chat_out, show_progress="hidden")
        for button, (question, _) in zip(prompts, SUGGESTIONS):
            button.click(lambda q=question: q, None, message, show_progress="hidden").then(
                ask, [message, conversation], chat_out, show_progress="hidden")

        # ---------------------------------------------------------------- switching views
        def show(scan: bool):
            return (gr.update(visible=scan), gr.update(visible=not scan),
                    gr.update(elem_classes=["tab", "on"] if scan else ["tab"]),
                    gr.update(elem_classes=["tab"] if scan else ["tab", "on"]), gr.update(visible=not scan))

        views = [scan_view, chat_view, to_scan, to_chat, new_chat]
        to_scan.click(lambda: show(True), None, views, show_progress="hidden")
        to_chat.click(lambda: show(False), None, views, show_progress="hidden")
    return demo


def main() -> None:
    removed = delete_old_runs(settings.exports_dir, settings.retention_days)
    if removed:
        print(f"Deleted {removed} completed questionnaire(s) older than {settings.retention_days} days")
    engine = build_engine()
    print(f"Loaded {len(engine.kb)} approved answers; writer: {engine.writer.label}")
    demo = create_app(engine, UsageLog(settings.usage_db))
    demo.queue(default_concurrency_limit=4, max_size=32).launch(
        server_name=settings.host, server_port=settings.port,
        allowed_paths=[str(settings.exports_dir), str(settings.policies_dir)])


if __name__ == "__main__":
    main()
