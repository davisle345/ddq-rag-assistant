# DDQ RAG Assistant

**Upload a due diligence or security questionnaire and get the same file back, filled in from your company's approved
past answers, with a short list of what a person still needs to check.** Each answer shows how closely it matched a
past question and the approved answer it came from. A chat view answers one-off questions from the same library.

This is an independent, smaller rebuild of a tool I designed and ran at work. It was rebuilt from scratch for this
portfolio: it keeps the idea and the overall architecture, but none of the employer's code or data. Everything in the repo is
fictional, including the company (*Acme Analytics*), its 80-answer library, its policies and the sample questionnaire.

| Document Scanner | Chat |
| --- | --- |
| ![Document Scanner start screen](docs/images/scanner-start.png) | ![Chat start screen](docs/images/chat-start.png) |

---

## The main win: hand it the whole questionnaire

Answering a questionnaire used to mean finding old answers, reading them, and retyping each one into the requester's
file. In the Document Scanner a person uploads the file as it arrived (Word, Excel or PDF) and gets back:

1. **The same file, filled in.** Answers go into the requester's own cells, columns and checkboxes.
2. **A "Needs attention" list.** Only the questions with no approved answer, weak matches (highlighted yellow in the
   file), and signatures. Everything else is a reused approved answer or a high-confidence match.
3. **The evidence for every answer.** Each card shows the question-match score, the questionnaire and date the
   answer came from, and the past question and answer word for word, so a reviewer can approve without searching.

![Document Scanner results](docs/images/scanner-results.png)

<details>
<summary>A card opened to show the past question and answer behind it</summary>

![Evidence on a review card](docs/images/scanner-evidence.png)

</details>

On the sample questionnaire (20 slots), the offline mode, with no language model at all, filled 17 in about
6 seconds: 16 answers and today's date. It flagged 6 of those answers to double-check and left 3 for a person: a
question the library cannot answer, the name of the person completing the form, and the signature.

## Why it exists

Companies that sell data or software to investors and enterprises answer the same security, privacy and compliance
questions dozens of times a year, each time worded slightly differently and in a different file format. The approved
answers already exist, but they are scattered across old questionnaires, inboxes and laptops. Every new questionnaire
repeats the search, answers drift between clients, and drafts wait days for review.

At work, the production version of this tool held about 1,900 approved answers. It produced first drafts in 15 to 50
seconds and cut a questionnaire from roughly a working day to one to two hours, mostly review (team-reported). A
65-question form came back with 62 answers and 3 flags. In a held-out test of 600 past questions, it answered 83%,
flagged 17%, and 88% of its answers were correct or mostly correct (graded by a model against the approved answer).
Those numbers are from that system, not from this rebuild.

## Architecture

```mermaid
flowchart LR
    F["Questionnaire<br/>Word / Excel / PDF"] --> R["Form readers<br/>find questions and answer slots"]
    C["Chat question"] --> E
    R --> E["Answer engine"]
    KB[("Approved answers CSV<br/>question, answer, source, date")] --> S
    E --> S["Hybrid search<br/>question vectors + Q&A vectors + BM25,<br/>fused with reciprocal rank fusion"]
    S --> D{"How close is the<br/>closest past question?"}
    D -->|"same question / 95%+"| U["Reuse the approved answer"]
    D -->|"under 45%"| N["Not found: flag for a person"]
    D -->|"in between"| W["Writer: Claude on Bedrock<br/>(or offline: closest answer)"]
    W --> G["Grounding check: numbers and<br/>standards must be in the evidence"]
    U --> O["Filled file + review sheet<br/>or chat answer + sources"]
    G --> O
    N --> O
```

| Module | Job |
| --- | --- |
| [`ddq_rag/knowledge.py`](ddq_rag/knowledge.py) | Loads the CSV, builds and caches the vectors and the BM25 index |
| [`ddq_rag/retrieval.py`](ddq_rag/retrieval.py) | Query clean-up and hybrid search with reciprocal rank fusion |
| [`ddq_rag/engine.py`](ddq_rag/engine.py) | The decision ladder: reuse, not found, reword or combine; confidence |
| [`ddq_rag/llm.py`](ddq_rag/llm.py) | The prompt, the Bedrock writer, the offline writer, reply parsing |
| [`ddq_rag/grounding.py`](ddq_rag/grounding.py) | Claims check and "years in business" refresh |
| [`ddq_rag/forms/`](ddq_rag/forms/) | Word, Excel and PDF readers and writers behind one small interface |
| [`ddq_rag/scanner.py`](ddq_rag/scanner.py) | Fills a whole document in parallel and writes the review sheet |
| [`app.py`](app.py) | The Gradio UI |

## Engineering decisions and trade-offs

**Reuse before generating.** Most questions have been asked before, so the engine climbs a ladder from the cheapest
step to the most expensive. It reuses an exact or 95%+ match, says "not found" below 45% without calling a model, and
only writes in between. Reused answers are identical across clients and cost nothing. The trade-off is that the
thresholds are tuned by hand, and a different library may need different values.

**Reciprocal rank fusion instead of weighted scores.** Embedding similarity and BM25 scores live on different scales,
and weighting them means re-tuning whenever the library changes. RRF only uses each record's rank in each list, so the
three signals combine without calibration. BM25 is there because embeddings blur exact terms such as "SOC 1" and
"SOC 2". The question-only similarity is kept separately, because it is the number a reviewer can understand.

**Check the model instead of trusting the prompt.** The prompt forbids hedging and invention, and the model must cite
the excerpts it used. After it answers, every number, percentage and named standard is checked against the evidence.
Anything missing drops the answer to Low confidence and is named on the review card.

**An offline writer behind the same interface.** `LLM_PROVIDER=auto` uses Claude when AWS credentials exist, and
otherwise falls back to a writer that returns the closest approved answer or "not found". The demo runs for anyone
without an AWS account, the tests need no network, and the screenshots show real output. It also shows how much the
reuse-first design does on its own: the offline mode fills most of the sample questionnaire.

**Write into the requester's file, by layout rules.** Each format implements three methods (`slots`, `write`,
`save`). The Word reader recognises three layouts: header tables with Question / Yes-No / Response columns, two-column
tables, and label rows ending in a colon. The Excel reader finds a title row with question and answer columns. Yes/No
answers are split into the short answer and the supporting detail, and ☐ boxes are ticked. The rules are predictable
and easy to test, but an unusual layout will not be recognised. The production version used a model call per row to
handle those, at double the cost.

**Answer in parallel, write once.** Questions are answered on a thread pool, then written on one thread in document
order. The document is never touched by two threads, and a PDF answer sheet keeps the PDF's order.

**Things a person must do stay with a person.** Signatures are never filled, dates get today's date, and a missing
answer is written as red REVIEW in the file rather than left blank, so it cannot be missed.

**Security by default.** The app listens on 127.0.0.1. `deploy/` puts it behind nginx and oauth2-proxy (any OIDC
provider with MFA); the signed-in email passed on by the proxy goes into the usage log. AWS access comes from SSO or an
instance role allowed to call one model. Completed questionnaires are deleted after 30 days.

## Lessons from running the production version

These shaped the rebuild:

- **Short answers are evidence too.** Discarding "No" as too short to be useful sent correct answers to review.
  Here, short answers are kept and only merged with copies of the same question.
- **Use rules wherever they are reliable.** A model asked to tick a "Yes" box sometimes returned nothing. Yes/No
  splitting and box ticking are fixed rules here.
- **Show results first, finish the slow parts later.** Waiting for a PDF conversion before showing any answers made the
  tool feel broken. The rebuild returns Word answer sheets for PDFs instead of rebuilding the PDF layout.
- **Behind a proxy, the app must know its public address**, or it builds `http://` download links that browsers block.
  The systemd unit in `deploy/` sets `GRADIO_ROOT_PATH` for that reason.
- **Reviewed answers go back into the library.** The newest source wins, so the next questionnaire starts from the
  reviewed wording.

## Getting started

You need Python 3.11+. AWS access is optional (without it the app runs in offline mode).

```bash
git clone https://github.com/davisle345/ddq-rag-assistant.git
cd ddq-rag-assistant
python -m venv .venv
.venv\Scripts\activate                # macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt       # includes PyTorch for the embeddings: allow several minutes
copy .env.example .env                # optional; macOS / Linux: cp .env.example .env
python app.py                         # http://127.0.0.1:7860
```

Then upload `samples/Example Capital - Vendor Due Diligence Questionnaire.docx` in Document Scanner, or ask "Do you
have a SOC 2 report?" in Chat. To use Claude, run `aws sso login --profile <name>` and set `AWS_PROFILE_NAME` in `.env`.
To use your own library, point `KNOWLEDGE_BASE_PATH` at a CSV with `ID, Question, Response, Source` columns (Source as
`Requester, Mon YYYY`) and set the `COMPANY_*` values.

| Command | What it does |
| --- | --- |
| `pip install -r requirements-dev.txt` then `pytest` | 17 tests: search, the decision ladder, grounding, Word / Excel / PDF reading and filling |
| `python -m ddq_rag.usage` | Usage report, including the questions the library could not answer |
| `python scripts/screenshots.py --offline` | Regenerates the screenshots in `docs/images/` |

## Where else this design works

The same pattern fits any repeated questionnaire where approved answers exist and a person signs off: retrieve them,
reuse them before generating, check the output, write into the requester's file, and flag what needs review.

| Problem | Knowledge base | What gets filled in |
| --- | --- | --- |
| Sales security reviews (SIG, CAIQ, custom spreadsheets) | Past questionnaires, SOC 2 report, policies | The prospect's spreadsheet; gaps go to the security team |
| RFP and grant responses | Past proposals and approved boilerplate | The buyer's or funder's response template |
| Insurance applications and renewals | Last year's applications, current controls | The insurer's form; changed facts flagged for the broker |
| Audit evidence requests | Past audit responses, control descriptions | The auditor's request list, with each item linked to its evidence |
| Business-customer KYC and onboarding | Corporate documents, ownership records | The bank's onboarding form; ownership and signature fields left for a person |
| HR, compensation and benefits surveys | Past survey answers, HR policies | The survey workbook; figures that changed since last year flagged |
| IT service desk replies | Resolved tickets and knowledge-base articles | A suggested reply with links to its sources, for an agent to send |

Only the CSV, the company settings and the policy mapping change between these uses.

## Limitations

- **Layout coverage is deliberately narrow.** Word free-text paragraphs, text boxes, content-control checkboxes and
  dropdowns are not filled. Excel sheets need a title row. PDFs come back as a Word answer sheet, not a filled PDF,
  and scanned PDFs cannot be read.
- **Thresholds are hand-tuned** on the sample library; a real library should be checked with a held-out test like the
  one described above, which this rebuild does not include yet.
- **The offline writer cannot merge answers or trim them** to what was asked. It only reuses or declines.
- **No multi-part question splitting.** "Do you have X? If yes, describe Y" is searched as one question.
- Next: a held-out accuracy script, content-control checkboxes, and adding reviewed answers back to the library from the
  review screen.

*Screenshots: captured with `scripts/screenshots.py --offline` on the sample data, so the answers shown are approved
answers reused word for word. The app follows the browser's light or dark theme.*

## License

MIT. See [LICENSE](LICENSE). The bundled Inter font is under the SIL Open Font License.
