# DDQ RAG Assistant

[![tests](https://github.com/davisle345/ddq-rag-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/davisle345/ddq-rag-assistant/actions/workflows/tests.yml)

Upload a due diligence questionnaire (DDQ) or security questionnaire and it fills in the file from your company's
past approved answers. Anything it isn't sure about is flagged for a person to check. At work, the original version
cut turnaround from two to three days or more to the same day.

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

**My part:** I built the answer library first: about 1,900 approved questions and answers I collected from past
emails, shared folders of old questionnaires, and the IT and sales staff who had answered them before.
Then I designed and built the work version end to end (search, answering, form filling, UI, accuracy test),
deployed it on EC2 for the team, and wrote this rebuild. The people who answer questionnaires used it day to day,
and managers reviewed the drafts it produced.

## The problem

Companies that sell data or software to investment firms get sent the same security, privacy and compliance questions
over and over, each time worded a little differently and in a different file format. At my company, sales passed
them to the IT team, who filled them in and attached the security policies. The answers already existed. Finding
them was the slow part:

- Past answers were spread across email threads, Google Drive folders, and files on people's desktops and in their
  Downloads folders.
- The same questionnaire often existed in several versions, and it wasn't clear which one had the latest answer.
- Questions outside one person's area waited on replies from other departments, and managers had to dig through old
  questionnaires to check each answer.
- When the person who downloaded a questionnaire got busy, it could sit half-filled for days.

One questionnaire usually took two to three days or more from arriving to being ready to send.

## Results at work

- **Same-day turnaround, down from two to three days or more.** Most questionnaires now go out the day they
  arrive (reported by the team, not timed). What's left is reviewing the draft and answering the few flagged questions.
- **A first draft in 15 to 50 seconds**, so a questionnaire no longer sits half-filled until someone has time for it.
- **One place to look.** About 1,900 approved answers in one library instead of inboxes, drives and desktops.
- **Short review lists.** One 65-question form came back with 62 answers filled in and 3 flagged: two signatures and
  a date.
- **Measured accuracy.** I hid each questionnaire's own answers and asked the tool 600 of its past questions. It
  answered 83% and flagged 17%. A model graded 88% of its answers as correct or mostly correct.

## How it works

You upload the questionnaire exactly as it was sent and click **Fill questionnaire**. The answers are written into
the original Word or Excel file, in the right cells and checkboxes. The results open on a "Needs attention" list, so
the reviewer only checks questions with no approved answer, partial matches and signature lines. Each card shows the
match score, which past questionnaire the answer came from and how old it is. Chat answers one question at a time,
with its sources beside the answer.

![Animated walkthrough of the Document Scanner](docs/images/scanner-demo.svg)

<details>
<summary>More screenshots: an expanded evidence card, and a chat answer with its sources</summary>

![Evidence on a review card](docs/images/scanner-evidence.png)

![Chat answer with sources](docs/images/chat-answer.png)

</details>

Both views use the same retrieval-augmented generation (RAG) engine:

![How a question is answered: search the approved answers, then reuse, draft or flag](docs/images/how-it-works.svg)

## Design decisions and trade-offs

**Reuse first, generate last.** A question that is at least 95% similar to a past one gets the approved answer
without a model call. Under 45%, it's flagged instead of guessed. The model only writes in between, so repeat
questions get the same approved wording for every client at no cost. The thresholds are hand-tuned, so a different
library may need different values.

**Rank fusion instead of weighted scores.** Search combines three rankings: similarity to past questions, similarity
to past question-and-answer pairs, and BM25 keywords. Their scores aren't on the same scale, so I combine ranks, which
needs no re-tuning when the library changes. BM25 is there because embeddings treat "SOC 1" and "SOC 2" as almost the
same thing.

**Checking the model instead of trusting the prompt.** Every number and named standard (SOC 2, ISO 27001, TLS 1.2)
in a drafted answer must also appear in the evidence, or the answer drops to Low confidence and the card says what's
missing. The same check stops "Do you have a SOC 2 Type 2 report?" from reusing the answer to "Do you have a SOC 2
report?".

**An offline mode.** Without AWS credentials, the app returns the closest approved answer or says nothing matched.
Anyone can run the demo, and the tests stay off the network.

**Filling forms with layout rules, not a model.** Each format implements the same three methods (`slots`, `write`,
`save`). Rules are predictable and easy to test but miss unusual layouts. The work version added a model call per
table row to cover those, which doubled the cost.

More detail on search, answering, form filling and the evaluation is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Deploying it on AWS at work

I deployed the work version on an EC2 instance the company already had, so the team could use it from their laptops
at no added cost.

- **No AWS keys anywhere.** The app ran under an IAM role that could only call Claude on Bedrock and read one S3
  prefix. Developers used AWS SSO profiles.
- **Locked-down access.** It was reachable only through the company VPN, behind single sign-on (OIDC with MFA,
  limited to one user group).
- **Scripted, reversible deploys.** PowerShell scripts synced the data from an encrypted S3 bucket, pulled the code,
  restarted the Windows services, checked the app responded, and could roll back to an earlier tag.

<details>
<summary>Diagram: how it ran at work, from the request to the deploy scripts</summary>

![The work setup: team laptops through the VPN and single sign-on to the app on EC2, which uses Bedrock, S3 and an IAM role, deployed by PowerShell scripts](docs/images/work-deployment.svg)

</details>

[deploy/](deploy/) has the Linux equivalent for this repo (nginx, oauth2-proxy, systemd, a least-privilege IAM
policy) and a step-by-step guide.

## Problems I ran into at work

- I first threw out very short past answers like "No" as useless. That sent correct answers to review, so they're
  kept now.
- Asking a model to tick a "Yes" box sometimes came back empty, so Yes/No handling is plain rules.
- Reviewers' fixes only lived in the finished file, so the same gaps came back next time. Reviewed answers now go
  back into the library, and the newest source wins when two disagree.

## Running it

You need Python 3.11 or newer. AWS is optional.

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
- **Use your own answers:** point `KNOWLEDGE_BASE_PATH` at a CSV with `ID, Question, Response, Source` columns.
- **Tests:** `pip install -r requirements-dev.txt`, then `pytest`.
- **Accuracy test:** `python -m ddq_rag.evaluate`.

| Folder | What's there |
| --- | --- |
| [`app.py`](app.py), [`ddq_rag/`](ddq_rag/) | The Gradio UI, and the engine: search, answering, fact check, form readers and writers |
| [`tests/`](tests/) | 22 unit tests, run on every push |
| [`data/`](data/) | The fictional answer library (CSV), its policy PDFs and a sample questionnaire |
| [`deploy/`](deploy/), [`docs/`](docs/) | Server setup, architecture notes and the README images |

## Limitations

- **Few layouts.** Free-text Word paragraphs, text boxes, content-control checkboxes and dropdowns aren't filled.
  Scanned PDFs can't be read, and other PDFs come back as a Word answer sheet.
- **Weak held-out results on the demo data.** With each sample questionnaire hidden, offline mode answered 19 of 80
  questions and 6 matched. The fictional library rarely asks the same thing twice, so hiding one questionnaire usually
  hides the only answer. I haven't run the test with Claude on this rebuild yet.
- **Next steps:** content-control checkboxes, a Claude run of the evaluation, and a button that saves a reviewer's
  correction back to the library.

## Other uses

The same setup fits any team that keeps answering the same questions from approved material, such as cyber
insurance renewals, HIPAA reviews from healthcare customers, IT and HR help desk questions, and customer support
replies drawn from past resolved tickets and help articles. Only the answer library and the company settings change.

## History and license

Earlier commits on `main` are my first versions (FAISS and Llama 3.3 through LangChain), with screens in
[`docs/images/before/`](docs/images/before/). The code is MIT licensed, see [LICENSE](LICENSE). The bundled Inter
font is under the SIL Open Font License.
