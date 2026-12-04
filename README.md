# DDQ RAG Assistant

You upload a due diligence or security questionnaire, and it fills in the file using your company's past approved
answers. Anything it isn't sure about gets flagged so a person can check it. There's also a chat page for asking a
single question.

I built the original version of this at work, where our team used it to answer investor and customer questionnaires.
This repo is a smaller version I rebuilt from scratch for my portfolio. It follows the same approach, but none of the
code or data comes from the company. The company in here (Acme Analytics), its 80 past answers, its policies and the
sample questionnaire are all made up.

<table>
  <tr>
    <th width="50%">Chat</th>
    <th width="50%">Document Scanner</th>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/chat-start.png" alt="Chat start screen" width="100%"></td>
    <td width="50%"><img src="docs/images/scanner-start.png" alt="Document Scanner start screen" width="100%"></td>
  </tr>
</table>

**Built with:** Python, Gradio, Sentence-Transformers (MiniLM) + BM25, Claude on AWS Bedrock, python-docx, openpyxl,
pdfplumber, SQLite, pytest. Deployment example with nginx, oauth2-proxy and systemd.

**My part:** I designed and built the work version end to end (search, answering, form filling, UI, accuracy test,
server and sign-in setup) and wrote this rebuild.

## Filling a questionnaire

The scanner is the part that saves the most time. Before this tool, someone would dig up old questionnaires, find the
closest answer to each question, and retype it into the new file. Now they upload the file exactly as the requester
sent it and click **Fill questionnaire**.

The answers are written straight into the original Word or Excel file, in the right cells and checkboxes. The results
screen opens on a "Needs attention" list, so the reviewer only looks at the answers that need a person:

- questions with no approved answer (marked REVIEW in the file)
- answers where the closest past question was only a partial match (highlighted yellow)
- signature lines, which it never fills in

Every card shows how close the match was, which questionnaire the answer came from and how old it is (anything over a
year is marked to re-check), and the original past question and answer. That way the reviewer can check an answer
without going to look for it, and copy it if they want to paste it somewhere else. A review sheet (CSV) with the same
details downloads alongside the filled file.

![Animated walkthrough of the Document Scanner](docs/images/scanner-demo.svg)

*The animation is drawn from a real offline run on the sample questionnaire. Screenshots of the actual app:*

<details>
<summary>Results screen, and a card expanded to show the past answer it used</summary>

![Document Scanner results](docs/images/scanner-results.png)

![Evidence on a review card](docs/images/scanner-evidence.png)

</details>

The sample questionnaire has 20 fields. Even in offline mode, with no language model involved, it filled 17 of them in
about 6 seconds. Six of those were flagged to double-check, and 3 were left for a person: one question the library
can't answer, the name of whoever is filling out the form, and the signature.

## Why I built it

Companies that sell data or software to investment firms get sent the same security, privacy and compliance questions
over and over. Each request uses slightly different wording and a different file format. The answers already existed
at my company, but they were scattered across old questionnaires, email threads and people's laptops. So every new
questionnaire meant searching again. Answers also drifted from one client to the next, and drafts sat waiting for
review.

At work the tool ran on about 1,900 approved answers. First drafts took 15 to 50 seconds. The team said a
questionnaire went from roughly a full day of work to an hour or two, most of it review. On one 65-question form,
62 answers came back filled in and 3 were flagged. I also ran a test where I hid each questionnaire's own answers and
asked the tool 600 of its past questions. It answered 83% and flagged the other 17%. A model graded its answers
against the approved ones and rated 88% of them correct or mostly correct. Those numbers are from the work version,
not this rebuild.

## How it works

```mermaid
flowchart LR
    F["Questionnaire<br/>Word / Excel / PDF"] --> R["Form readers<br/>find questions and answer slots"]
    C["Chat question"] --> E
    R --> E["Answer engine"]
    KB[("Approved answers CSV<br/>question, answer, source, date")] --> S
    E --> S["Hybrid search<br/>question vectors + Q&A vectors + BM25,<br/>combined with reciprocal rank fusion"]
    S --> D{"How close is the<br/>closest past question?"}
    D -->|"same question / 95%+"| U["Reuse the approved answer"]
    D -->|"under 45%"| N["Flag it for a person"]
    D -->|"in between"| W["Writer: Claude on Bedrock<br/>(or offline: closest answer)"]
    W --> G["Check numbers and standards<br/>against the evidence"]
    U --> O["Filled file + review sheet<br/>or chat answer + sources"]
    G --> O
    N --> O
```

| File | What it does |
| --- | --- |
| [`ddq_rag/knowledge.py`](ddq_rag/knowledge.py) | Loads the CSV and builds (and caches) the vectors and the BM25 index |
| [`ddq_rag/retrieval.py`](ddq_rag/retrieval.py) | Cleans up the question and runs the hybrid search |
| [`ddq_rag/engine.py`](ddq_rag/engine.py) | Decides whether to reuse, write, or flag, and sets the confidence |
| [`ddq_rag/llm.py`](ddq_rag/llm.py) | The prompt, the Bedrock and offline writers, and reply parsing |
| [`ddq_rag/grounding.py`](ddq_rag/grounding.py) | The fact check, and keeping "years in business" current |
| [`ddq_rag/forms/`](ddq_rag/forms/) | Reading and writing Word, Excel and PDF questionnaires |
| [`ddq_rag/scanner.py`](ddq_rag/scanner.py) | Fills a whole document and writes the review sheet |
| [`app.py`](app.py) | The Gradio UI |

More detail is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Design decisions

**Reuse first, generate last.** Most questions have been asked before. If a question is the same as a past one (or at
least 95% similar), the tool returns the approved answer without calling a model. If nothing is even 45% similar, it
flags the question instead of guessing. The model only gets involved for questions in between. That keeps answers
consistent across clients and skips the model most of the time. The downside is that I tuned those thresholds by hand
on this library, so a different library might need different numbers.

**Ranking with reciprocal rank fusion.** Search combines three rankings: similarity to past questions, similarity to
past question-and-answer pairs, and BM25 keyword matching. Embedding scores and BM25 scores aren't on the same scale.
Weighting them would mean re-tuning every time the library changed, so I combine their ranks instead. BM25 is in the
mix because embeddings treat "SOC 1" and "SOC 2" as nearly the same thing. The match percentage shown to reviewers is
the plain question similarity, because that number is the easiest to understand.

**Not just trusting the prompt.** The prompt tells the model to use only the evidence, not to hedge, and to cite the
excerpts it used. After it answers, a check looks for every number, percentage and named standard (SOC 2, ISO 27001,
TLS 1.2 and so on) in the evidence. If one isn't there, the answer drops to Low confidence and the card says what was
missing. The same check runs on the question: "Do you have a SOC 2 Type 2 report?" is a very close match to "Do you
have a SOC 2 report?", but the answer to the second one (a Type 1 report) doesn't answer the first. When the question
names something the matched question doesn't, the answer is never reused as-is and is marked Low.

**An offline mode.** If no AWS credentials are found, the app switches to a writer that returns the closest approved
answer or says nothing matched. It started as a way to let anyone run the demo and to keep the tests off the network.
It also showed how much the reuse-first approach does on its own, since it handles most of the sample questionnaire.

**Filling forms with layout rules.** Word, Excel and PDF each implement the same three methods: `slots`, `write` and
`save`. The Word reader handles tables with Question / Yes-No / Response columns, two-column tables, and single-cell
rows ending in a colon. The Excel reader looks for a header row with question and answer columns. Yes/No answers are
split into the short answer and the explanation, and ☐ boxes get ticked. Rules are predictable and easy to test, but
they miss unusual layouts. The work version used an extra model call per table row to handle those, which doubled the
cost.

**Answering in parallel, writing in order.** Questions are answered on a thread pool, then all the writing happens on
one thread, top to bottom. Only one thread ever touches the document, and a PDF's answer sheet stays in the PDF's
order.

**Leaving some things to people.** Signatures are never filled in, date fields get today's date, and a missing answer
is written as REVIEW in red so it can't slip through as a blank.

**Security.** The app only listens on localhost. The files in `deploy/` put it behind nginx and oauth2-proxy (any OIDC
provider with MFA), and the signed-in user's email goes into the usage log. AWS access comes from SSO or an instance
role that can only call one model. Completed questionnaires are deleted after 30 days.

## Testing it on questions it hasn't seen

`python -m ddq_rag.evaluate` runs the same kind of test I used at work. For each questionnaire in the library, it hides
every answer from that questionnaire, asks its questions again using only the others, and compares each answer with
the approved one it hid. The comparison is word overlap, not a model, so it is repeatable and on the strict side: a
correct answer worded very differently counts as a miss. Every question and result goes into
`generated/evaluation.csv`.

On the sample library in offline mode, the results are modest, and they show why the flags matter:

| | |
| --- | --- |
| Questions asked | 80 |
| Flagged for a person | 61 (76%) |
| Answered | 19, of which 6 matched the hidden approved answer |

Most questions get flagged because the sample library rarely asks the same thing twice across questionnaires. A real
library has far more overlap, and the work version answered 83% on the same kind of test. Of the 19 answered, most are
Medium confidence, which the scanner highlights for a person to check. The misses are the interesting part:

- Without a model to judge relevance, the offline writer will reuse a "privacy policy" answer for an "information
  security policy" question when the right answer has been hidden. That is the main thing the Claude writer adds:
  it can say the excerpts don't actually answer the question.
- Two questionnaires answered "How many people do you employ?" differently (85 and "> 50"). The test flags this as
  a conflict in the library itself, the same answer drift that motivated the project. The newest answer wins, but
  someone should pick the right one.

## How it got here

| Version | What it was |
| --- | --- |
| v0 to v2 (earlier commits on `main`) | A local proof of concept, then a chat app over a CSV of past answers: FAISS search, Llama 3.3 on Bedrock through LangChain, a template cache, and a scanner that exported questions and answers to a CSV for someone to copy into the form. Its screens are in [`docs/images/before/`](docs/images/before/). |
| Work version | Filled the original Word, Excel and PDF files, added hybrid search, the fact check, Claude, single sign-on and a usage log, and was used by the team on real client questionnaires. |
| This rebuild | Written from scratch with the same approach: a smaller codebase, rank fusion instead of hand-weighted scores, an offline mode, a test suite and a held-out evaluation. |

The biggest change from v2 is the output. v2 gave you a list of answers. Every version since gives you back the
requester's own file, filled in, with only the uncertain answers left to check.

## What I learned from the work version

- I originally threw out very short past answers like "No" because they didn't seem useful. That sent correct
  answers to review. This version keeps them and only merges duplicates of the same question.
- Asking a model to tick a "Yes" box sometimes came back empty, so Yes/No handling is plain rules here.
- People thought the tool was broken while it waited on a PDF conversion before showing anything. This version
  returns a Word answer sheet for PDFs instead of rebuilding the PDF.
- Behind the proxy, the app built `http://` download links that browsers blocked. The systemd file sets
  `GRADIO_ROOT_PATH` to fix that.
- Reviewed answers went back into the library after each questionnaire, and the newest source wins. Each
  questionnaire made the next one a little better.

## Running it

You need Python 3.11 or newer. AWS is optional; without it the app runs in offline mode.

```bash
git clone https://github.com/davisle345/ddq-rag-assistant.git
cd ddq-rag-assistant
python -m venv .venv
.venv\Scripts\activate                # macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt       # includes PyTorch, so this takes a few minutes
copy .env.example .env                # optional; macOS / Linux: cp .env.example .env
python app.py                         # http://127.0.0.1:7860
```

Try uploading `samples/Example Capital - Vendor Due Diligence Questionnaire.docx` in Document Scanner, or ask "Do you
have a SOC 2 report?" in Chat.

To use Claude, run `aws sso login --profile <name>` and put the profile name in `AWS_PROFILE_NAME` in `.env`. To use
your own answers, point `KNOWLEDGE_BASE_PATH` at a CSV with `ID, Question, Response, Source` columns (Source looks like
`Northwind Capital, Apr 2026`) and update the `COMPANY_*` settings.

Other commands:

- `pip install -r requirements-dev.txt`, then `pytest` runs the 22 tests (search, answer decisions, the fact check,
  Word / Excel / PDF filling, and the evaluation).
- `python -m ddq_rag.evaluate` runs the held-out test above; add `--writer auto` to use Claude.
- `python -m ddq_rag.usage` prints a usage report, including the questions the library couldn't answer.
- `python scripts/screenshots.py --offline` regenerates the screenshots.

## Other uses

The same setup works for most repeated paperwork where approved answers already exist and someone signs off at the
end. You'd swap out the CSV, the company settings and the policy list; everything else stays the same.

| Use case | What goes in the library | What gets filled in |
| --- | --- | --- |
| Security reviews in sales (SIG, CAIQ, custom spreadsheets) | Past questionnaires, SOC 2 report, policies | The prospect's spreadsheet, with gaps sent to the security team |
| RFPs and grant applications | Past proposals and standard sections | The buyer's or funder's template |
| Insurance applications and renewals | Last year's applications, current controls | The insurer's form, with changed facts flagged for the broker |
| Audit evidence requests | Past audit responses, control descriptions | The auditor's request list, linked to the evidence |
| KYC and onboarding for business customers | Corporate documents, ownership records | The bank's onboarding form, with ownership and signatures left for a person |
| HR and benefits surveys | Past survey answers, HR policies | The survey workbook, with changed figures flagged |
| IT service desk | Resolved tickets, help articles | A draft reply with links to its sources, for an agent to send |

## Limitations

- It only recognises a few layouts. Free-text Word paragraphs, text boxes, content-control checkboxes and dropdowns
  aren't filled in. Excel sheets need a header row. PDFs come back as a Word answer sheet, and scanned PDFs can't be
  read at all.
- The thresholds were tuned by hand on the sample library. Run `python -m ddq_rag.evaluate` on a real library before
  trusting them.
- The offline writer can only reuse an answer or decline. It can't combine answers, trim one down to what was asked,
  or notice that a close match is about something else.
- The evaluation's word-overlap score undercounts correct answers that are worded differently. I haven't run it with
  Claude on this rebuild yet.
- Multi-part questions ("Do you have X? If yes, describe Y") are searched as one question instead of being split.
- Things I'd add next: content-control checkboxes, and a button on the review screen that saves a corrected answer
  back to the library.

The screenshots were taken in offline mode on the sample data, so every answer shown is a past answer reused as is.
The app also has a light theme that follows your browser setting.

## License

MIT, see [LICENSE](LICENSE). The bundled Inter font is under the SIL Open Font License.
