"""Pydantic schemas shared by the API and the evaluation pipeline."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

Difficulty = Literal["easy", "intermediate", "advanced"]
QuestionType = Literal["technical", "behavioral", "situational", "role_specific", "fundamentals", "hr"]
Mode = Literal["practice", "mock", "targeted", "review"]

DIMENSIONS = (
    "correctness",             # technical / role correctness
    "relevance_completeness",  # relevance and completeness
    "clarity_organization",    # clarity and organization
    "examples_evidence",       # examples / evidence / reasoning
    "language",                # English sentence formation (never dominant)
)


class Evidence(BaseModel):
    text: str = Field(description="Short description of the point")
    evidence_quote: str = Field(description="Short quote from the candidate transcript")
    kind: Literal["strength", "omission", "incorrect", "correction"] = "strength"


class LanguageFeedback(BaseModel):
    you_said: str
    clearer_option: str
    issue: str


class DeliveryFeedback(BaseModel):
    notes: list[str] = Field(default_factory=list)
    possible_pronunciation_flags: list[str] = Field(default_factory=list)


class LlmEvaluation(BaseModel):
    """Structured JSON the LLM must return per submitted answer."""

    dimension_scores: dict[str, float] = Field(
        description="0-100 scores for correctness, relevance_completeness, clarity_organization, examples_evidence, language"
    )
    strengths: list[Evidence] = Field(default_factory=list)
    gaps: list[Evidence] = Field(default_factory=list)
    corrections: list[Evidence] = Field(default_factory=list)
    model_answer: str = ""
    tips: list[str] = Field(default_factory=list)
    language_feedback: list[LanguageFeedback] = Field(default_factory=list)
    interpretation_note: str = ""
    confidence: Literal["high", "medium", "low"] = "medium"
    suggested_follow_up: str = ""


class ScoreBreakdown(BaseModel):
    dimension: str
    raw_score: float
    weight: float
    weighted_points: float


class EvaluationResult(BaseModel):
    overall_score: float
    breakdown: list[ScoreBreakdown]
    strengths: list[Evidence]
    gaps: list[Evidence]
    corrections: list[Evidence]
    model_answer: str
    tips: list[str]
    language_feedback: list[LanguageFeedback]
    delivery: DeliveryFeedback = Field(default_factory=DeliveryFeedback)
    interpretation_note: str = ""
    confidence: str = "medium"
    provisional: bool = False
    user_disagreement: Optional[str] = None
    re_evaluated: bool = False


class Profile(BaseModel):
    job_title: str = ""
    industry: str = ""
    seniority: str = ""
    country_region: str = ""
    interview_types: list[str] = Field(default_factory=list)  # technical/behavioral/situational/hr/role_specific
    notes: str = ""
    completed: bool = False


class ProfileIn(BaseModel):
    job_title: str = ""
    industry: str = ""
    seniority: str = ""
    country_region: str = ""
    interview_types: list[str] = Field(default_factory=list)
    notes: str = ""
    completed: bool = True


class SessionStartIn(BaseModel):
    mode: Mode
    difficulty: Difficulty = "intermediate"
    question_count: int = Field(default=5, ge=1, le=30)
    mix: dict[str, int] = Field(
        default_factory=dict,
        description="Question-type -> count, e.g. {'technical': 2, 'behavioral': 2}. Empty = auto.",
    )
    target_competencies: list[str] = Field(default_factory=list)
    role_domain: Optional[str] = None
    repeat_missed_topics: bool = False


class EvaluateIn(BaseModel):
    transcript: str = Field(min_length=1)
    edited_by_user: bool = False
    follow_up_transcript: str = ""


class CorrectionIn(BaseModel):
    comment: str = Field(min_length=1)
    re_evaluate: bool = True


class QuestionOut(BaseModel):
    id: str
    pack_id: str
    role_domain: str
    competency: str
    difficulty: Difficulty
    question_text: str
    question_type: QuestionType
    follow_up: str = ""
    source_label: str = "Practice question (curated)"
    source_url: str = ""
    source_retrieved: str = ""
    # Hidden fields (expected key points / rubric / model answer) are only
    # returned to the UI after the answer has been submitted, via /review.
    revealed: bool = False
    expected_key_points: list[str] = Field(default_factory=list)
    common_misconceptions: list[str] = Field(default_factory=list)
    evaluation_rubric: str = ""
    model_answer: str = ""


def question_public(q: dict[str, Any]) -> QuestionOut:
    return QuestionOut(
        id=q["id"],
        pack_id=q.get("pack_id", ""),
        role_domain=q.get("role_domain", ""),
        competency=q.get("competency", ""),
        difficulty=q.get("difficulty", "intermediate"),
        question_text=q["question_text"],
        question_type=q.get("question_type", "technical"),
        follow_up=q.get("follow_up", "") or "",
        source_label=q.get("source_label", "Practice question (curated)"),
        source_url=q.get("source_url", "") or "",
        source_retrieved=q.get("source_retrieved", "") or "",
        revealed=False,
    )


def question_full(q: dict[str, Any]) -> QuestionOut:
    out = question_public(q)
    out.revealed = True
    out.expected_key_points = q.get("expected_key_points", [])
    out.common_misconceptions = q.get("common_misconceptions", [])
    out.evaluation_rubric = q.get("evaluation_rubric", "")
    out.model_answer = q.get("model_answer", "")
    return out
