from datetime import date

from ddq_rag.engine import AnswerEngine
from ddq_rag.grounding import claims, refresh_years, unsupported_claims
from ddq_rag.knowledge import parse_source_date
from ddq_rag.llm import parse_reply, visible_part
from ddq_rag.retrieval import prepare_query, search


def test_source_dates():
    assert parse_source_date("Northwind Capital, Apr 2025") == date(2025, 4, 1)
    assert parse_source_date("Atlas, September 2026") == date(2026, 9, 1)
    assert parse_source_date("no date here") is None


def test_query_preparation_maps_aliases_typos_and_acronyms():
    q = prepare_query("Does Acme have a SOC2 and MFA? complience", {"acme": "Acme Analytics"})
    assert "acme analytics" in q and "soc 2" in q and "multi-factor" in q and "compliance" in q


def test_search_ranks_the_matching_record_first(kb):
    hits = search(kb, "Is data encrypted at rest and in transit?")
    assert hits[0].record.id == "Q3"
    assert hits[0].question_similarity > 0.5


def test_search_keeps_one_copy_of_a_repeated_answer(kb):
    answers = [h.record.answer for h in search(kb, "SOC 2 report", k=10)]
    assert len(answers) == len(set(answers))


def test_exact_question_reuses_the_newest_answer(engine):
    a = engine.answer("do you have a soc 2 report")
    assert a.status == "reused" and a.confidence == "High"
    assert a.text == "Yes, we have a SOC 2 Type 1 report."           # Sep 2026 beats Apr 2024


def test_unrelated_question_is_not_found_without_a_model(engine):
    a = engine.answer("What is the airspeed velocity of an unladen swallow?")
    assert not a.found and a.needs_review


def test_years_in_business_stays_current(engine):
    a = engine.answer("How many years has the company been in business?")
    assert str(date.today().year - 2010) in a.text


class ScriptedWriter:
    label = "scripted"

    def __init__(self, reply):
        self.reply = reply

    def write(self, question, evidence, mode):
        yield from (self.reply[i:i + 7] for i in range(0, len(self.reply), 7))


def test_written_answer_with_an_unsupported_number_is_flagged(kb):
    engine = AnswerEngine(kb, ScriptedWriter("ANSWER: Yes, data is encrypted with AES-512 and TLS 1.2.\nSOURCES: 1"))
    a = engine.answer("Is all data encrypted at rest and in transit?")
    assert a.status == "written"
    assert "AES-512" in a.warnings and a.confidence == "Low"


def test_streaming_yields_text_then_the_answer(kb):
    engine = AnswerEngine(kb, ScriptedWriter("ANSWER: Yes, all data is encrypted at rest using AES-256.\nSOURCES: 1"))
    out = list(engine.stream("Is all data encrypted at rest and in transit?"))
    assert all(isinstance(x, str) for x in out[:-1]) and out[-2].startswith("Yes")
    assert "SOURCES" not in out[-2]
    assert out[-1].text == "Yes, all data is encrypted at rest using AES-256."


def test_a_more_specific_question_is_not_answered_by_a_general_one(engine):
    a = engine.answer("Do you have a SOC 2 Type 2 report?")
    assert a.status != "reused" and a.confidence == "Low"
    if a.found:
        assert "SOC 2 Type 2" in a.warnings


def test_reply_parsing():
    r = parse_reply("ANSWER: Yes, we do.\nSOURCES: 2, 1, 2")
    assert r.found and r.text == "Yes, we do." and r.sources == [2, 1]
    assert not parse_reply("NOT FOUND: no policy on that").found
    assert visible_part("NOT FO") == "" and visible_part("ANSWER: Yes, we\nSOU") == "Yes, we"


def test_grounding_helpers():
    assert {"SOC 2 Type 1", "99.9%"} <= set(claims("We have a SOC 2 Type 1 report and 99.9% uptime."))
    assert unsupported_claims("We use AES-256 and ISO 27001.", ["Data is encrypted with AES-256."]) == ["ISO 27001"]
    assert refresh_years("We have been in business for 14 years.", "Years in business?", 2010, date(2026, 1, 1)) == \
        "We have been in business for 16 years."
    assert refresh_years("15", "Years in business:", 2010, date(2026, 5, 1)) == "16"
    assert refresh_years("15 years", "How many years of experience does your CISO have?", 2010) == "15 years"
