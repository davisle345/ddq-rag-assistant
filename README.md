# DDQ RAG Assistant

[![tests](https://github.com/davisle345/ddq-rag-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/davisle345/ddq-rag-assistant/actions/workflows/tests.yml)

Upload a due diligence or security questionnaire and it fills in the file from your company's past approved answers.
Anything it isn't sure about is flagged for a person to check. At work, the original version of this cut a
questionnaire from about a full day of work to an hour or two.

I built that original version at my job, where the team used it on real investor and customer questionnaires. This
repo is a smaller version I rebuilt from scratch for my portfolio. It follows the same approach, but none of the code
or data comes from the company. The company here (Acme Analytics), its 80 past answers, its policies and the sample
questionnaire are all made up.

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
pdfplumber, SQLite, pytest, GitHub Actions.

**Deployed on:** AWS EC2, with IAM roles, S3, AWS SSO, OIDC single sign-on with MFA, PowerShell deployment scripts
and Windows services. This repo includes a Linux version of the setup (nginx, oauth2-proxy, systemd).

**My part:** I designed and built the work version end to end (search, answering, form filling, UI, accuracy test)
and deployed it on EC2 for the team, then wrote this rebuild. The people who answer questionnaires used it day to day, and
managers reviewed the drafts it produced.

## The problem

Companies that sell data or software to investment firms get sent the same security, privacy and compliance questions
over and over. Each request uses slightly different wording and a different file format. At my company the answers
already existed, but they were scattered across old questionnaires, email threads and people's laptops. Every new
questionnaire meant:

- searching for old answers, then reading through them to find the closest one
- retyping each answer into the requester's file
- waiting on a manager's review, with answers that drifted from one client to the next

## Results at work

The work version ran on about 1,900 approved answers.

- **First drafts in 15 to 50 seconds**, instead of filling in each question by hand.
- **About a day of work down to an hour or two** per questionnaire, mostly review (reported by the team, not timed).
- **Short review lists.** One 65-question form came back with 62 answers filled in and 3 flagged: two signatures and
  a date.
- **Measured accuracy.** I hid each questionnaire's own answers and asked the tool 600 of its past questions. It
  answered 83% and flagged 17%. A model graded 88% of its answers as correct or mostly correct against the approved
  ones.

These numbers are from the work version, not this rebuild.

## How it works

The app opens on Chat for quick one-off questions. The Document Scanner tab is where most of the time is saved.

**Document Scanner.** You upload the questionnaire exactly as it was sent and click
**Fill questionnaire**. The answers are written into the original Word or Excel file, in the right cells and
checkboxes. The results open on a "Needs attention" list, so the reviewer only checks:

- questions with no approved answer (written as REVIEW in the file)
- answers where the closest past question was only a partial match (highlighted yellow)
- signature lines, which it never fills in

Each card shows the match score, which questionnaire the answer came from and how old it is (anything over a year
is marked to re-check), and the original past question and answer. A review sheet (CSV) downloads alongside the file.

![Animated walkthrough of the Document Scanner](docs/images/scanner-demo.svg)

The **All answers** tab lists every question on the form, including the ones answered with high confidence, so a
reviewer can scan the whole questionnaire in one place before downloading it.

<table>
  <tr>
    <th width="50%">Needs attention</th>
    <th width="50%">All answers</th>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/scanner-results.png" alt="Needs attention list" width="100%"></td>
    <td width="50%"><img src="docs/images/scanner-all-answers.png" alt="All answers list" width="100%"></td>
  </tr>
</table>

**Chat.** You ask one question (or click a suggested one) and the answer streams in. A Sources panel shows the approved answers it came from,
the match score and confidence, and any related policy PDFs to download.

<details>
<summary>More screenshots: an expanded evidence card, and a chat answer with its sources</summary>

![Evidence on a review card](docs/images/scanner-evidence.png)

![Chat answer with sources](docs/images/chat-answer.png)

</details>

Both views use the same answer engine:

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

| Where | What's there |
| --- | --- |
| [`app.py`](app.py) | The Gradio UI: Document Scanner and Chat |
| [`ddq_rag/knowledge.py`](ddq_rag/knowledge.py), [`retrieval.py`](ddq_rag/retrieval.py) | Loading the CSV, the cached indexes, hybrid search |
| [`ddq_rag/engine.py`](ddq_rag/engine.py), [`llm.py`](ddq_rag/llm.py), [`grounding.py`](ddq_rag/grounding.py) | Deciding to reuse, write or flag; the prompt and writers; the fact check |
| [`ddq_rag/forms/`](ddq_rag/forms/), [`scanner.py`](ddq_rag/scanner.py) | Reading and filling Word, Excel and PDF files; the review sheet |
| [`ddq_rag/evaluate.py`](ddq_rag/evaluate.py), [`tests/`](tests/) | The held-out accuracy test and 22 unit tests |
| [`data/`](data/) | The fictional answer library (CSV), its policy PDFs and a sample questionnaire to try |
| [`deploy/`](deploy/), [`docs/`](docs/ARCHITECTURE.md) | Server setup example and the detailed architecture notes |

## Design decisions and trade-offs

**Reuse first, generate last.** If a question matches a past one word for word (or is at least 95% similar), the
tool returns the approved answer without calling a model. If nothing is even 45% similar, it flags the question
instead of guessing. The model only writes answers in between. Repeat questions get the same approved wording for
every client, at no cost. The trade-off is that I tuned those thresholds by hand, so a different library may need
different values.

**Reciprocal rank fusion instead of weighted scores.** Search combines three rankings: similarity to past questions,
similarity to past question-and-answer pairs, and BM25 keywords. Embedding scores and BM25 scores aren't on the same
scale, and weighting them would mean re-tuning whenever the library changed, so I combine their ranks instead. BM25
is there because embeddings treat "SOC 1" and "SOC 2" as almost the same thing.

**Checking the model instead of trusting the prompt.** The prompt tells the model to use only the evidence and to
cite the excerpts it used. After it answers, every number, percentage and named standard (SOC 2, ISO 27001, TLS 1.2
and so on) must also appear in the evidence, or the answer drops to Low confidence and the card says what's missing.
The same check runs on the question. "Do you have a SOC 2 Type 2 report?" is a very close match for "Do you have a
SOC 2 report?", but the Type 1 answer to the second doesn't answer the first, so it's never reused as-is.

**An offline mode.** Without AWS credentials, the app uses a writer that returns the closest approved answer or says
nothing matched. Anyone can run the demo, and the tests stay off the network. It also shows what reuse does on its
own. Because the sample questionnaire's questions are all in the library, offline mode filled 17 of its 20 fields in
under 10 seconds.

**Filling forms with layout rules.** Word, Excel and PDF each implement the same three methods: `slots`, `write` and
`save`. The Word reader handles Question / Yes-No / Response tables, two-column tables and label rows ending in a
colon. Yes/No answers are split into the short answer and the explanation, and ☐ boxes are ticked. Rules are
predictable and easy to test, but they miss unusual layouts. The work version used an extra model call per table row
to cover those, which doubled the cost.

**Answering in parallel, writing in order.** Questions are answered on a thread pool, but only one thread writes to
the document, top to bottom.

## Deploying it on AWS at work

I deployed the work version on an EC2 instance so the team could use it from their own laptops without running
anything locally.

- **Reusing an existing server.** It ran on a Windows Server EC2 instance the company already had, with its owner's
  agreement, so it added no cost. A new Linux instance, or sign-in on a load balancer, would have been cleaner, but
  both cost more and needed more testing.
- **Not disturbing what was already there.** I took an EBS snapshot first and checked the existing IIS sites before
  and after. The app and the sign-in proxy ran in their own folder and port, as Windows services under separate
  low-privilege accounts, at lower CPU priority than the existing workloads, and restarted themselves if they stopped.
- **No AWS keys anywhere.** The app assumed a dedicated IAM role through the instance profile. That role could only
  call the Claude model on Bedrock and read one S3 prefix. On laptops, developers used AWS SSO profiles.
- **Data out of git.** The knowledge base and policy PDFs lived in a private, encrypted, versioned S3 bucket, and a
  PowerShell script synced them to the server. A second script pulled the code from GitHub, reinstalled packages only
  when they changed, restarted the services, checked the app responded, and could roll back to an earlier tag.
- **Locked-down access.** People reached it only through the company VPN and single sign-on (OIDC with MFA, limited to
  one user group). The firewall accepted connections only from the VPN, and a scheduled task kept the HTTPS
  certificate current. The signed-in email went into the usage log.

`deploy/` has the Linux equivalent for this repo: nginx for HTTPS, oauth2-proxy for single sign-on, a hardened systemd
unit, and a least-privilege IAM policy. Its [README](deploy/README.md) walks through putting it on an EC2 instance.
Completed questionnaires are deleted after 30 days in both setups.

## Problems I ran into at work

- I first threw out very short past answers like "No" as useless. That sent correct answers to review, so short
  answers are kept now.
- Asking a model to tick a "Yes" box sometimes came back empty, so Yes/No handling is plain rules.
- People thought the tool had frozen while it waited on a PDF conversion before showing anything. PDFs now come back
  as a Word answer sheet.
- Behind the proxy, the app built `http://` download links that browsers blocked. The systemd file sets
  `GRADIO_ROOT_PATH` to fix that.
- A reviewer's fixes only lived in the finished file, so the same gaps came back on the next questionnaire. I started
  adding reviewed answers back to the library after each one, and the newest source wins when two disagree.

## Running it

You need Python 3.11 or newer. AWS is optional; without it the app runs in offline mode.

```bash
git clone https://github.com/davisle345/ddq-rag-assistant.git
cd ddq-rag-assistant
python -m venv .venv
.venv\Scripts\activate                # macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt       # includes PyTorch, so this takes a few minutes
python app.py                         # http://127.0.0.1:7860
```

Ask "Do you have a SOC 2 report?" in Chat, or upload
`data/samples/Example Capital - Vendor Due Diligence Questionnaire.docx` in Document Scanner.

- **Use Claude:** copy `.env.example` to `.env`, run `aws sso login --profile <name>` and set `AWS_PROFILE_NAME`.
- **Use your own answers:** point `KNOWLEDGE_BASE_PATH` at a CSV with `ID, Question, Response, Source` columns
  (Source looks like `Northwind Capital, Apr 2026`) and set the `COMPANY_*` values.
- **Tests:** `pip install -r requirements-dev.txt`, then `pytest`.
- **Accuracy test:** `python -m ddq_rag.evaluate` (add `--writer auto` to use Claude).
- **Usage report:** `python -m ddq_rag.usage` lists usage and the questions the library couldn't answer.

## Limitations

- **Few layouts.** Free-text Word paragraphs, text boxes, content-control checkboxes and dropdowns aren't filled.
  Excel sheets need a header row. PDFs come back as a Word answer sheet, and scanned PDFs can't be read.
- **Modest held-out results on the sample data.** With each questionnaire hidden, offline mode answered 19 of 80
  questions and flagged the rest. Only 6 of those 19 matched the hidden answer. The fictional library rarely repeats a
  question, and without a model the offline writer can't tell that a "privacy policy" answer doesn't fit an
  "information security policy" question. I haven't run the test with Claude on this rebuild yet. The full breakdown
  is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#evaluation-evaluatepy).
- **Hand-tuned thresholds.** Run the accuracy test on a real library before trusting them.
- **No multi-part splitting.** "Do you have X? If yes, describe Y" is searched as one question.
- **Next steps:** content-control checkboxes, a Claude run of the evaluation, and a button that saves a reviewer's
  correction back to the library.

## Other uses

The same setup fits most repeated paperwork where approved answers exist and someone signs off at the end. Only the
CSV, the company settings and the policy list change.

| Use case | What goes in the library | What gets filled in |
| --- | --- | --- |
| Security reviews in sales (SIG, CAIQ, custom spreadsheets) | Past questionnaires, SOC 2 report, policies | The prospect's spreadsheet, with gaps sent to the security team |
| RFPs and grant applications | Past proposals and standard sections | The buyer's or funder's template |
| Insurance applications and renewals | Last year's applications, current controls | The insurer's form, with changed facts flagged |
| Audit evidence requests | Past audit responses, control descriptions | The auditor's request list, linked to the evidence |
| KYC onboarding for business customers | Corporate documents, ownership records | The bank's form, with ownership and signatures left for a person |
| IT service desk | Resolved tickets, help articles | A draft reply with links to its sources, for an agent to send |

## How it got here

The earlier commits on `main` are my first versions: a chat app over a CSV using FAISS, Llama 3.3 through LangChain,
and a scanner that only exported answers to a CSV for someone to copy into the form (screens in
[`docs/images/before/`](docs/images/before/)). The work version changed the output to the requester's own filled-in
file. This rebuild keeps that, with a smaller codebase, rank fusion, an offline mode, tests and a held-out evaluation.

## License

MIT, see [LICENSE](LICENSE). The bundled Inter font is under the SIL Open Font License. The screenshots and animation
were captured in offline mode on the sample data, and the app also has a light theme that follows your browser.
