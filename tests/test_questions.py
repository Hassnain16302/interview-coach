"""Question selection rules and import labelling rules."""
import random

import pytest

from app.questions import QuestionBank, sanitize_untrusted

FIXED = random.Random(1234)


@pytest.fixture()
def bank(app_env, tmp_path):
    b = QuestionBank(extra_path=tmp_path / "imported.json")
    return b


def test_bank_loads_seed_questions(bank):
    qs = bank.all_questions()
    assert len(qs) >= 30, "seed bank should be modest but useful"
    for q in qs:
        assert q["question_text"].rstrip().endswith(("?", ".")), q["id"]
        assert q["expected_key_points"], q["id"]
        assert q["evaluation_rubric"], q["id"]
        assert q["model_answer"], q["id"]
        assert q["question_type"] in ("technical", "behavioral", "situational",
                                      "role_specific", "fundamentals", "hr")


def test_selection_never_repeats_within_session(bank):
    for _ in range(30):
        picks = bank.select(count=8, rng=FIXED)
        ids = [q["id"] for q in picks]
        assert len(ids) == len(set(ids))
        assert len(ids) == 8


def test_mix_is_respected(bank):
    picks = bank.select(count=4, mix={"behavioral": 2, "technical": 2}, rng=FIXED)
    types = sorted(q["question_type"] for q in picks)
    assert types.count("behavioral") == 2
    assert types.count("technical") == 2


def test_targeted_prefers_weak_competencies(bank):
    comps = bank.competencies()
    weak = comps[:2]
    picks = bank.select(count=4, target_competencies=weak, rng=FIXED)
    matched = [q for q in picks if q["competency"] in weak]
    assert matched, "targeted selection should use weak competencies when available"


def test_exclude_ids_respected(bank):
    all_ids = {q["id"] for q in bank.all_questions()}
    excluded = set(list(all_ids)[:5])
    for _ in range(10):
        picks = bank.select(count=6, exclude_ids=excluded, rng=FIXED)
        assert not (set(q["id"] for q in picks) & excluded)


def test_imported_labelled_unverified_with_one_source(bank):
    bank.import_questions([{"question_text": "What is your management style?", "url": "https://a.example/x"}])
    q = next(q for q in bank.all_questions() if q["question_text"].startswith("What is your management"))
    assert q["source_label"] == "practice question (imported, unverified frequency)"
    assert "frequent" not in q["source_label"].lower() or "unverified" in q["source_label"]


def test_imported_labelled_multiple_sources_only_with_two_urls(bank):
    bank.import_questions([{
        "question_text": "How do you handle pressure at work?",
        "url": "https://a.example/x",
        "sources": ["https://a.example/x", "https://b.example/y"],
    }])
    q = next(q for q in bank.all_questions() if q["question_text"].startswith("How do you handle pressure"))
    assert q["source_label"] == "commonly asked (multiple sources)"


def test_import_never_claims_frequently_asked_without_support(bank):
    """A single-source question must not be sold as 'frequently asked'."""
    bank.import_questions([{"question_text": "Why should we hire you exactly?", "url": "https://one.example/z"}])
    for q in bank.all_questions():
        if q["id"].startswith("imp-"):
            label = q["source_label"].lower()
            assert "frequently asked" not in label
            assert "commonly asked" not in label or "multiple sources" in label


def test_duplicate_import_is_idempotent(bank):
    bank.import_questions([{"question_text": "Tell me about a deadline you met?"}])
    bank.import_questions([{"question_text": "Tell me about a deadline you met?"}])
    matches = [q for q in bank.all_questions() if "deadline you met" in q["question_text"]]
    assert len(matches) == 1


def test_sanitize_untrusted():
    assert len(sanitize_untrusted("x" * 9000)) == 4000
    assert "\x00" not in sanitize_untrusted("a\x00b")
