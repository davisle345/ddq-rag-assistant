# Architecture

The short version, with the diagram, is in the [README](../README.md#how-it-works). This page covers the details.

## Data

The library is one CSV with `ID, Question, Response, Source` columns. `Source` is `Requester, Mon YYYY`, and its date
is the tie-breaker: when two approved answers are equally relevant, the newer one wins. Rows without a question or a
response are skipped. The CSV is read once at start-up into immutable `Record`s.

## Indexes (`knowledge.py`)

| Index | Built from | Answers the question |
| --- | --- | --- |
| Question vectors | each past question | "Is this the same question, reworded?" |
| Q+A vectors | question and answer together | "Does this past answer talk about the topic?" |
| BM25 | question and answer tokens | "Does it contain the exact terms?" ("SOC 1" vs "SOC 2", policy names) |

The vectors come from `all-MiniLM-L6-v2` on the CPU, normalised so that a dot product is cosine similarity. They are
cached in `generated/cache/vectors-<hash>.npz`; the hash covers the model name and every question and answer, so any
edit to the CSV rebuilds the cache and nothing stale is ever served. Search is a matrix-vector product in numpy. At this
size (thousands of rows) that takes milliseconds, so a vector database would only add an extra service to run.

## Search (`retrieval.py`)

1. The query is lower-cased, common typos are fixed, company-name aliases collapse to one name, and a few acronyms are
   spelled out (MFA, PII, MNPI, SSO).
2. Each index ranks the whole library; the top 20 of each take part in **reciprocal rank fusion**:
   `score = Σ 1 / (60 + rank)`. Rank fusion needs no calibration between cosine and BM25 scales.
3. Hits are ordered by fused score, newest first between ties, and repeated copies of the same approved answer are
   dropped. A short answer ("No") is only merged with copies given to the same question, because "No" means something
   only together with its question.

Each hit keeps its question-only similarity. It decides what the engine does next, and it is the "question match"
percentage a reviewer sees.

## Answering (`engine.py`)

| Step | Condition | Result | Model call |
| --- | --- | --- | --- |
| Reuse | the same question word for word, or 95%+ similar | the approved answer, High confidence | no |
| Not found | closest past question under 45% | flagged for a person | no |
| Reword | closest past question 82% to 95% | the writer keeps that answer's wording | yes |
| Combine | 45% to 82% | the writer builds an answer from up to 5 excerpts | yes |

If a "reword" attempt comes back NOT FOUND (the close question was really about something else), the engine retries
once in "combine" mode. Answers are cached per normalised question, so a questionnaire that repeats a question, or two
people asking the same thing, produce one answer.

**Confidence.** High at 85%+ question match, Medium at 70%+, otherwise Low. Any unsupported claim makes it Low.

**Grounding (`grounding.py`).** After writing, every number, percentage, amount and named standard (SOC 2 Type 1,
ISO 27001, TLS 1.2, AES-256, HIPAA, ...) in the answer must appear somewhere in the evidence answers. The check runs
before the "years in business" refresh, which rewrites a stale count such as "14 years" to the current value from
`COMPANY_FOUNDING_YEAR`.

## Writers (`llm.py`)

Both writers get the same input: the question, the numbered excerpts with their sources and match scores, and the mode.

- **BedrockWriter** streams from the Bedrock Converse API. The system prompt is the same for every call and marked for
  prompt caching. The prompt asks for `ANSWER: ... / SOURCES: 1, 3` or `NOT FOUND: ...`. A two-line text format streams
  cleanly to the UI, where JSON would arrive half-finished.
- **OfflineWriter** returns the excerpt with the closest question if it is at least 60% similar, else NOT FOUND.

`LLM_PROVIDER=auto` picks Bedrock when boto3 finds credentials and the offline writer otherwise.

## Documents (`forms/`, `scanner.py`)

Every format implements `slots()`, `write(slot, text, mark, style)` and `save(path)`. A `Slot` is one place an answer
goes, with a human-readable location ("Table 2, row 4", "Security!D7") and the section it belongs to.

| Format | Layouts recognised | Output |
| --- | --- | --- |
| Word | header tables (Question / Yes-No / Response), two-column tables, ☐ Yes ☐ No cells, label rows ending in ":" | the same .docx |
| Excel | a title row with question and answer (and optional Yes/No) columns, within the first 25 rows | the same .xlsx / .xlsm |
| PDF | numbered questions, lines ending in "?" or ":", "Please describe ..." lines | a Word answer sheet |

`fill_document` answers the distinct questions on a thread pool (4 by default), then writes every slot on one thread in
document order. It applies the review rules (signatures never filled, dates get today's date, missing answers written
as red REVIEW, non-High answers highlighted yellow) and writes a review CSV beside the filled file. Each run gets its
own folder, and folders older than `EXPORT_RETENTION_DAYS` are deleted at start-up.

## Evaluation (`evaluate.py`)

Leave-one-questionnaire-out: for each Source, `KnowledgeBase.without_source` drops its rows (reusing the vectors
already computed, so nothing is embedded twice), and each of its questions is asked of the rest. Answers are compared
with the hidden approved answer by content-word F1. A Yes/No mismatch is always a miss, a short answer contained in a
longer one counts as a match, and declined questions count as flagged. The run also lists questions the library
answers in more than one way (`KnowledgeBase.conflicts`). Results go to `generated/evaluation.csv`.

Results on the sample library with the offline writer:

| | |
| --- | --- |
| Questions asked | 80 |
| Flagged for a person | 61 (76%) |
| Answered | 19, of which 6 agreed with the hidden approved answer |
| Conflicts found in the library | 1 ("How many people do you employ?" is answered 85 and "> 50") |

Most questions are flagged because the fictional library rarely asks the same thing in two questionnaires, so hiding
one questionnaire usually hides the only answer. Most misses come from the offline writer reusing the closest answer
on a different topic (a privacy policy answer for an information security policy question), which is the judgement
the Claude writer is there to make. The work version scored 83% answered on the same kind of test, with a model as
the grader.

## UI (`app.py`, `ui.py`)

Gradio Blocks with two views. `ui.py` turns results into HTML (summary chips, review cards, the sources panel) as pure
functions, so they can be tested and restyled without touching the app. Every answer is logged to SQLite
(`usage.py`), with the signed-in email when the app runs behind the proxy. `python -m ddq_rag.usage` prints usage
and the questions the library could not answer.

## Deployment (`deploy/`)

```
browser ──HTTPS──> nginx ──> oauth2-proxy (OIDC + MFA, one email domain) ──> app on 127.0.0.1:7860 ──> Bedrock
```

The app trusts the `X-Forwarded-Email` header only because it listens on localhost behind the proxy. The systemd unit
runs it as an unprivileged user with a read-only file system outside its folder. The IAM policy allows invoking one
model and nothing else.

## More lessons from the work version

- People thought the tool had frozen while it waited on a PDF conversion before showing anything. PDFs now come back
  as a Word answer sheet straight away.
- Behind the proxy, the app built `http://` download links that browsers blocked. The systemd unit sets
  `GRADIO_ROOT_PATH` to fix that.
- On the shared Windows server, I took an EBS snapshot first, ran the app and the sign-in proxy as services under
  separate low-privilege accounts at lower CPU priority than the existing workloads, and checked the existing sites
  before and after.
