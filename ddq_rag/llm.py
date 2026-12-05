"""Who writes an answer when the library has no word-for-word match.

BedrockWriter   Claude (or any Bedrock chat model) through the Converse API, streamed.
OfflineWriter   No model at all: returns the closest approved answer unchanged, or "not found". It lets anyone run the
                demo without an AWS account, and it is what the tests use.

Both receive the same numbered evidence and return text in the same small format, parsed by `parse_reply`:
    ANSWER: <text>
    SOURCES: 1, 3
or
    NOT FOUND: <what is missing>
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator, Protocol

from ddq_rag.retrieval import Hit

SYSTEM_TEMPLATE = """You draft answers to due diligence questionnaires on behalf of {company}. You receive numbered \
excerpts from questionnaires the company has already answered and approved.

Rules:
1. Use only facts stated in the excerpts' ANSWERS. The excerpts' questions are context, not facts.
2. Write as the company ("we"), keeping the wording, tone and length of the approved answers.
3. Answer exactly what is asked. Leave out names, versions, dates and vendors unless the question asks for them.
4. For a yes/no question start with "Yes," or "No,".
5. When the question asks for one value (a name, number, date, email address or phone number), reply with the value only.
6. Never hedge: no "may", "might", "likely", "appears", "suggests", "indicates". If the excerpts do not directly answer \
the question, reply NOT FOUND instead of guessing.
7. Never mention excerpts, sources, requesters or other companies in the answer.

Reply in exactly one of these two formats:
ANSWER: <the answer>
SOURCES: <numbers of the excerpts you used, e.g. 1, 3>

NOT FOUND: <what information is missing, in a few words>"""

MODE_NOTES = {
    "reword": "Excerpt 1 asks the same thing in different words. Reuse its answer's wording, changing only what this "
              "question requires. Do not add facts from other excerpts.",
    "combine": "No excerpt asks exactly this. Build the answer from the excerpts that directly address it, starting from "
               "the most relevant one, and ignore the rest.",
}


def build_user_message(question: str, evidence: list[Hit], mode: str) -> str:
    blocks = [f"[{n}] Q: {h.record.question}\n    A: {h.record.answer}\n    (from {h.record.source or 'unknown'}, "
              f"question match {h.question_similarity:.0%})" for n, h in enumerate(evidence, start=1)]
    return f"{MODE_NOTES[mode]}\n\nExcerpts:\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"


@dataclass(frozen=True)
class Reply:
    text: str
    sources: list[int]       # 1-based excerpt numbers
    found: bool


_SOURCES = re.compile(r"\n\s*SOURCES?\s*:\s*(.*)$", re.IGNORECASE | re.DOTALL)


def parse_reply(raw: str) -> Reply:
    body = raw.strip()
    if re.match(r"NOT\s+FOUND", body, re.IGNORECASE):
        return Reply(re.sub(r"^NOT\s+FOUND\s*:?\s*", "", body, flags=re.IGNORECASE), [], False)
    sources: list[int] = []
    m = _SOURCES.search(body)
    if m:
        sources = [int(n) for n in re.findall(r"\d+", m.group(1))]
        body = body[:m.start()]
    body = re.sub(r"^ANSWER\s*:\s*", "", body.strip(), flags=re.IGNORECASE).strip()
    return Reply(body, list(dict.fromkeys(sources)), bool(body))


def visible_part(raw: str) -> str:
    """What to show while a reply is still streaming: the answer text without its labels."""
    head = raw.lstrip().upper()
    if head.startswith("NOT FOUND") or "NOT FOUND".startswith(head) or "ANSWER:".startswith(head):
        return ""                                                       # "N", "NOT F", "ANS": the label is still arriving
    text = re.sub(r"^\s*ANSWER\s*:\s*", "", raw, flags=re.IGNORECASE)
    lines = text.split("\n")
    last = lines[-1].strip().upper()
    if len(lines) > 1 and (last.startswith("SOURCE") or "SOURCES:".startswith(last)):
        lines = lines[:-1]
    text = "\n".join(lines)
    return _SOURCES.split(text)[0].strip() if _SOURCES.search(text) else text.strip()


class Writer(Protocol):
    label: str

    def write(self, question: str, evidence: list[Hit], mode: str) -> Iterator[str]:
        """Yield the reply as it is produced."""


class OfflineWriter:
    label = "Offline mode"                                        # reuses the closest approved answer as is
    MIN_MATCH = 0.60

    def write(self, question: str, evidence: list[Hit], mode: str) -> Iterator[str]:
        best = evidence[0] if evidence else None                  # the engine puts its best match first
        if best is None or best.question_similarity < self.MIN_MATCH:
            yield "NOT FOUND: no approved answer is close enough"
            return
        yield f"ANSWER: {best.record.answer}\nSOURCES: 1"


class BedrockWriter:
    def __init__(self, model_id: str, region: str, profile: str = "", company: str = "the company"):
        import boto3
        from botocore.config import Config

        session = boto3.Session(profile_name=profile or None, region_name=region)
        self._client = session.client("bedrock-runtime", config=Config(read_timeout=60, retries={"max_attempts": 3}))
        self.model_id = model_id
        self.label = "Claude on Bedrock" if "anthropic" in model_id else model_id
        self._system = SYSTEM_TEMPLATE.format(company=company)

    def write(self, question: str, evidence: list[Hit], mode: str) -> Iterator[str]:
        response = self._client.converse_stream(
            modelId=self.model_id,
            # The system prompt is the same for every question, so it is marked for prompt caching.
            system=[{"text": self._system}, {"cachePoint": {"type": "default"}}],
            messages=[{"role": "user", "content": [{"text": build_user_message(question, evidence, mode)}]}],
            inferenceConfig={"maxTokens": 700},
        )
        for event in response["stream"]:
            text = event.get("contentBlockDelta", {}).get("delta", {}).get("text")
            if text:
                yield text


def make_writer(provider: str, model_id: str, region: str, profile: str, company: str) -> Writer:
    """provider "auto" uses Bedrock when AWS credentials are available, and the offline writer otherwise."""
    if provider == "offline":
        return OfflineWriter()
    if provider == "auto":
        try:
            import boto3
            if boto3.Session(profile_name=profile or None).get_credentials() is None:
                return OfflineWriter()
        except Exception:
            return OfflineWriter()
    return BedrockWriter(model_id, region, profile, company)
