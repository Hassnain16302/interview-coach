"""Core scoring: weights per difficulty, language never dominates, question-type adaptation."""
import pytest

from app import evaluation, persistence


def _settings_with_weights(**overrides):
    settings = persistence.get_settings()
    for diff, vals in overrides.items():
        settings["weights"][diff] = vals
    return settings


def test_easy_weights_language_is_zero():
    w = evaluation.effective_weights("easy", "technical")
    assert w["language"] == 0.0
    assert w["correctness"] == pytest.approx(45.0, abs=0.6)


def test_language_weight_capped_at_15_even_if_configured_higher():
    settings = _settings_with_weights(advanced={
        "correctness": 30, "relevance_completeness": 20, "clarity_organization": 20,
        "examples_evidence": 15, "language": 50,  # deliberately abusive setting
    })
    w = evaluation.effective_weights("advanced", "technical", settings)
    assert w["language"] <= 15.0
    assert sum(w.values()) == pytest.approx(100.0, abs=0.5)


def test_correct_but_imperfect_english_beats_fluent_but_wrong():
    correct_imperfect = {"correctness": 90, "relevance_completeness": 85,
                         "clarity_organization": 70, "examples_evidence": 70, "language": 25}
    fluent_wrong = {"correctness": 35, "relevance_completeness": 45,
                    "clarity_organization": 85, "examples_evidence": 35, "language": 95}
    for diff in ("easy", "intermediate"):
        a = evaluation.compute_score(correct_imperfect, diff, "technical")["overall_score"]
        b = evaluation.compute_score(fluent_wrong, diff, "technical")["overall_score"]
        assert a > b, f"at {diff}, a technically correct answer must outrank fluent but wrong"


def test_behavioral_questions_weight_evidence_higher():
    tech = evaluation.effective_weights("intermediate", "technical")
    beh = evaluation.effective_weights("intermediate", "behavioral")
    assert beh["examples_evidence"] > tech["examples_evidence"]
    assert beh["correctness"] < tech["correctness"]
    assert sum(beh.values()) == pytest.approx(100.0, abs=0.5)


def test_weights_are_editable_and_used():
    custom = _settings_with_weights(easy={
        "correctness": 100, "relevance_completeness": 0, "clarity_organization": 0,
        "examples_evidence": 0, "language": 0,
    })
    w = evaluation.effective_weights("easy", "technical", custom)
    assert w["correctness"] == pytest.approx(100.0, abs=0.01)
    result = evaluation.compute_score({"correctness": 50, "relevance_completeness": 100,
                                       "clarity_organization": 100, "examples_evidence": 100,
                                       "language": 100}, "easy", "technical", custom)
    assert result["overall_score"] == pytest.approx(50.0, abs=0.5)


def test_breakdown_is_transparent():
    result = evaluation.compute_score({"correctness": 80, "relevance_completeness": 80,
                                       "clarity_organization": 80, "examples_evidence": 80,
                                       "language": 80}, "intermediate", "technical")
    assert len(result["breakdown"]) == 5
    for row in result["breakdown"]:
        assert set(row) >= {"dimension", "raw_score", "weight", "weighted_points"}
    assert result["overall_score"] == pytest.approx(80.0, abs=0.6)


def test_out_of_range_scores_clamped():
    result = evaluation.compute_score({"correctness": 250, "relevance_completeness": -20,
                                       "clarity_organization": 50, "examples_evidence": 50,
                                       "language": 50}, "easy", "technical")
    by_dim = {r["dimension"]: r["raw_score"] for r in result["breakdown"]}
    assert by_dim["correctness"] == 100.0
    assert by_dim["relevance_completeness"] == 0.0


def test_delivery_indicators_are_labelled_approximate():
    d = evaluation.delivery_indicators("um this is um uh a very um uh repetitive um answer uh yeah", 6)
    assert any("approximate" in n.lower() for n in d["notes"])
    assert d["filler_count"] >= 4
