"""Bank size, field coverage, and source-labelling discipline.

These tests guard the two bank guarantees:
1. the pool is broad enough to be useful across fields (multi-file seed loading), and
2. no question ever claims 'commonly asked' without recorded sources.
"""
from app.questions import QuestionBank

VALID_TYPES = {"technical", "behavioral", "situational", "role_specific", "fundamentals", "hr"}
KNOWN_LABELS = {
    "commonly asked (multiple sources)",
    "Practice question (curated)",
    "practice question (curated)",
    "practice question (curated, industry reference)",
    "Practice question (imported, unverified frequency)",
}


def _bank(tmp_path):
    return QuestionBank(extra_path=tmp_path / "imported.json")


def test_bank_is_vast_not_minimal(tmp_path):
    qs = _bank(tmp_path).all_questions()
    assert len(qs) >= 90, f"bank should cover many fields, got {len(qs)}"


def test_multiple_seed_files_load(tmp_path):
    """QuestionBank must load every data/seed*.json, not just the original file."""
    b = _bank(tmp_path)
    files = b._seed_files()
    assert len(files) >= 3, f"expected several seed packs, found {[f.name for f in files]}"
    pack_ids = {q["pack_id"] for q in b.all_questions()}
    assert len(pack_ids) >= 12


def test_every_question_type_present(tmp_path):
    qs = _bank(tmp_path).all_questions()
    types = {q["question_type"] for q in qs}
    assert types == VALID_TYPES, f"missing types: {VALID_TYPES - types}"


def test_field_coverage(tmp_path):
    """Packs must cover the major professional fields, not just software."""
    domains = " ".join(q.get("role_domain", "") for q in _bank(tmp_path).all_questions()).lower()
    packs = " ".join(q.get("pack_id", "") for q in _bank(tmp_path).all_questions()).lower()
    haystack = domains + " " + packs
    for field in ("software", "data", "sales", "marketing", "finance", "human",
                  "project", "health", "teach", "support", "general", "product"):
        assert field in haystack, f"bank has no coverage for: {field}"


def test_source_labels_are_honest(tmp_path):
    qs = _bank(tmp_path).all_questions()
    multi_claimed = 0
    for q in qs:
        label = q.get("source_label") or ""
        assert label in KNOWN_LABELS, f"{q['id']}: unknown source label {label!r}"
        src = q.get("source") or {}
        if "multiple sources" in label.lower():
            # claiming 'commonly asked' requires a recorded source trail
            assert src.get("url") or len(src.get("sources") or []) >= 1, q["id"]
            if len(src.get("sources") or []) >= 2:
                multi_claimed += 1
    assert multi_claimed >= 10, "most 'commonly asked' packs should list 2+ observed sources"


def test_model_answers_marked_for_behavioral(tmp_path):
    """Behavioral model answers must warn they are examples to personalize."""
    qs = _bank(tmp_path).all_questions()
    behavioral = [q for q in qs if q["question_type"] == "behavioral"]
    assert behavioral
    marked = [q for q in behavioral
              if "example" in q["model_answer"].lower() or "adapt" in q["model_answer"].lower()
              or "replace" in q["model_answer"].lower() or "personalize" in q["model_answer"].lower()]
    assert len(marked) >= len(behavioral) * 0.7, "behavioral model answers must be marked as examples"
