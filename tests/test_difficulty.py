"""Difficulty levels produce different, spec-compliant scoring expectations."""
import pytest

from app import evaluation

ANSWER_DIMS = {
    "correctness": 75, "relevance_completeness": 75,
    "clarity_organization": 75, "examples_evidence": 75, "language": 40,
}


def test_same_answer_scores_differ_across_difficulty():
    scores = {
        d: evaluation.compute_score(ANSWER_DIMS, d, "technical")["overall_score"]
        for d in ("easy", "intermediate", "advanced")
    }
    assert scores["easy"] > scores["intermediate"] > scores["advanced"], (
        "with mediocre language, the same answer must score highest on easy "
        "(grammar barely matters) and lowest on advanced (professional phrasing expected)"
    )


def test_language_dimension_penalizes_only_where_weighted():
    weak_language = dict(ANSWER_DIMS, language=0)
    strong_language = dict(ANSWER_DIMS, language=100)
    easy_delta = (
        evaluation.compute_score(strong_language, "easy", "technical")["overall_score"]
        - evaluation.compute_score(weak_language, "easy", "technical")["overall_score"]
    )
    adv_delta = (
        evaluation.compute_score(strong_language, "advanced", "technical")["overall_score"]
        - evaluation.compute_score(weak_language, "advanced", "technical")["overall_score"]
    )
    assert easy_delta == pytest.approx(0.0, abs=0.01)  # 0% language weight on easy
    assert adv_delta == pytest.approx(15.0, abs=0.6)   # capped 15% on advanced
    assert adv_delta < 20, "language can never dominate even at advanced"


def test_weights_match_documented_table():
    easy = evaluation.effective_weights("easy", "technical")
    inter = evaluation.effective_weights("intermediate", "technical")
    adv = evaluation.effective_weights("advanced", "technical")
    assert easy["correctness"] == pytest.approx(45, abs=0.6)
    assert easy["language"] == 0
    assert inter["correctness"] == pytest.approx(35, abs=0.6)
    assert inter["language"] == pytest.approx(10, abs=0.6)
    assert adv["correctness"] == pytest.approx(30, abs=0.6)
    assert adv["language"] == pytest.approx(15, abs=0.6)
    for w in (easy, inter, adv):
        assert sum(w.values()) == pytest.approx(100, abs=0.5)
