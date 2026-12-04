from ddq_rag.evaluate import overlap, run, summary, verdict
from ddq_rag.llm import OfflineWriter


def test_overlap_and_verdicts():
    assert overlap("We encrypt data with AES-256.", "All data is encrypted with AES-256") > 0.5
    assert verdict("No", "No", True) == ("agrees", 1.0)
    assert verdict("Yes, we do.", "No, we do not.", True)[0] == "differs"
    assert verdict("", "Yes", False)[0] == "flagged"
    assert verdict("16", "We have been in business for 16 years.", True)[0] == "agrees"     # short form of the same fact
    assert verdict("85", "> 50 (US)", True)[0] == "differs"


def test_hiding_a_questionnaire_removes_its_rows(kb):
    hidden = kb.without_source("Granite Peak, Sep 2026")
    assert len(hidden) == len(kb) - 1
    assert hidden.question_vectors.shape[0] == len(hidden)
    assert all(r.source != "Granite Peak, Sep 2026" for r in hidden.records)


def test_conflicting_answers_to_the_same_question_are_reported(kb):
    groups = kb.conflicts()
    assert len(groups) == 1 and groups[0][0].source == "Granite Peak, Sep 2026"     # newest first


def test_run_answers_a_repeated_question_from_another_questionnaire(kb):
    results = run(kb, OfflineWriter())
    soc2 = [r for r in results if r.source == "Granite Peak, Sep 2026"][0]
    assert soc2.verdict == "agrees"                      # the Apr 2024 copy of the question still answers it
    assert "Questions asked: 7" in summary(results)
