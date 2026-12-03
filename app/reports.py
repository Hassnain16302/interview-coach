"""Session reports and cross-session progress tracking.

Reports are generated locally from stored answers/evaluations. Scores are
always framed as practice feedback — never a hiring prediction.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Optional

from . import persistence
from .evaluation import DIMENSION_LABELS

COMPETENCY_LABELS = {
    "teamwork": "Teamwork", "conflict_resolution": "Conflict resolution",
    "resilience": "Resilience / learning from failure", "time_management": "Time management & prioritization",
    "ownership": "Ownership & initiative", "learning_agility": "Learning agility",
    "adaptability": "Adaptability", "judgment": "Judgment & decision-making",
    "ethics": "Ethics & integrity", "problem_solving": "Problem solving",
    "communication": "Communication", "motivation": "Motivation & fit",
    "self_awareness": "Self-awareness", "curiosity": "Curiosity",
    "debugging": "Debugging & troubleshooting", "system_design": "Systems & trade-off thinking",
    "data_literacy": "Data literacy", "analytical_thinking": "Analytical thinking",
    "customer_focus": "Customer focus", "execution": "Execution & delivery",
    "leadership": "Leadership", "general": "General",
}


def _comp_label(c: str) -> str:
    return COMPETENCY_LABELS.get(c, c.replace("_", " ").title())


def build_session_report(session_id: str, bank_questions: list[dict[str, Any]]) -> dict[str, Any]:
    session = persistence.get_session(session_id)
    if not session:
        raise ValueError(f"Session not found: {session_id}")
    answers = persistence.list_answers(session_id)
    evals = persistence.list_evaluations(session_id)
    qmap = {q["id"]: q for q in bank_questions}

    per_question = []
    scores = []
    comp_scores: dict[str, list[float]] = defaultdict(list)
    dim_scores: dict[str, list[float]] = defaultdict(list)
    gap_kinds: Counter = Counter()
    all_gaps: list[dict[str, Any]] = []
    language_items: list[dict[str, Any]] = []
    delivery_notes: list[str] = []

    eval_by_answer = {e["answer_id"]: e for e in evals}

    for a in answers:
        q = qmap.get(a["question_id"], {})
        ev = eval_by_answer.get(a["id"])
        entry = {
            "question_id": a["question_id"],
            "question_text": q.get("question_text", a["question_id"]),
            "question_type": q.get("question_type", ""),
            "competency": q.get("competency", "general"),
            "skipped": bool(a["skipped"]),
            "duration_seconds": a["duration_seconds"],
            "original_transcript": a["original_transcript"],
            "final_transcript": a["final_transcript"],
            "edited_by_user": bool(a["edited_by_user"]),
            "follow_up_question": a.get("follow_up_question", ""),
            "follow_up_transcript": a.get("follow_up_transcript", ""),
            "evaluation": None,
        }
        if ev:
            payload = ev["payload"]
            entry["evaluation"] = {
                "overall_score": ev["overall_score"],
                "breakdown": ev["breakdown"],
                "strengths": payload.get("strengths", []),
                "gaps": payload.get("gaps", []),
                "corrections": payload.get("corrections", []),
                "model_answer": payload.get("model_answer", ""),
                "tips": payload.get("tips", []),
                "language_feedback": payload.get("language_feedback", []),
                "delivery": payload.get("delivery", {}),
                "interpretation_note": payload.get("interpretation_note", ""),
                "confidence": payload.get("confidence", "medium"),
                "provisional": ev.get("provisional", False),
                "user_disagreement": payload.get("user_disagreement", ""),
                "re_evaluated": payload.get("re_evaluated", False),
            }
            scores.append(ev["overall_score"])
            comp_scores[q.get("competency", "general")].append(ev["overall_score"])
            for bd in ev["breakdown"]:
                dim_scores[bd["dimension"]].append(bd["raw_score"])
            for g in payload.get("gaps", []):
                gap_kinds[g.get("kind", "omission")] += 1
                all_gaps.append({**g, "competency": q.get("competency", "general"),
                                 "question_text": q.get("question_text", "")})
            language_items.extend(payload.get("language_feedback", []))
            for n in (payload.get("delivery", {}) or {}).get("notes", []):
                delivery_notes.append(n)
        per_question.append(entry)

    overall = round(sum(scores) / len(scores), 1) if scores else None

    # --- strengths / weaknesses (tentative when little evidence) ---
    def ranked(d: dict[str, list[float]]) -> list[dict[str, Any]]:
        out = []
        for comp, vals in d.items():
            out.append({
                "competency": comp,
                "label": _comp_label(comp),
                "avg_score": round(sum(vals) / len(vals), 1),
                "evidence_count": len(vals),
                "tentative": len(vals) < 2,
            })
        return out

    comp_ranked = sorted(ranked(comp_scores), key=lambda x: x["avg_score"], reverse=True)
    strongest = [c for c in comp_ranked if c["avg_score"] >= (overall or 0)][:4]
    weakest = [c for c in comp_ranked if c["avg_score"] < (overall or 0)][-4:][::-1]

    # --- recurring gap patterns ---
    pattern_counter: Counter = Counter()
    for g in all_gaps:
        key = g["text"][:90]
        pattern_counter[key] += 1
    recurring = [{"pattern": k, "count": v} for k, v in pattern_counter.most_common(5) if v >= 1]

    # --- English development notes (kept separate from technical ability) ---
    issue_counter: Counter = Counter()
    for item in language_items:
        issue_counter[(item.get("issue") or "unspecified").lower()[:80]] += 1
    english_notes = {
        "recurring_patterns": [{"pattern": k, "count": v} for k, v in issue_counter.most_common(5)],
        "examples": language_items[:6],
        "practice_goals": _english_goals(language_items),
        "statement": (
            "Language feedback is about sentence formation and clarity only. "
            "Accent is never scored and is not a measure of competence."
        ),
    }

    # --- study plan ---
    weak_comps = [w["competency"] for w in weakest] or [c["competency"] for c in comp_ranked[-2:]]
    study_plan = {
        "focus_competencies": weak_comps,
        "actions": [
            f"Practice one question on '{_comp_label(c)}' per session and review the model answer only after answering."
            for c in weak_comps[:3]
        ] + [
            "Re-record one answer per week and compare your transcript against the key points list.",
        ],
        "recommended_question_ids": _recommended_questions(weak_comps, bank_questions, [a["question_id"] for a in answers]),
    }

    improvement = _improvement_comparison(session_id, overall)

    return {
        "session": {k: session[k] for k in (
            "id", "created_at", "ended_at", "mode", "difficulty", "question_count", "status", "total_seconds")},
        "profile": persistence.get_profile(),
        "overall_score": overall,
        "score_trend": _trend(session_id),
        "score_disclaimer": (
            "This score is practice feedback from a small local model on a sample of questions. "
            "It is NOT a prediction of whether you will get hired."
        ),
        "per_question": per_question,
        "strongest_competencies": strongest,
        "weakest_competencies": weakest,
        "recurring_error_patterns": recurring,
        "gap_kinds": dict(gap_kinds),
        "dimension_averages": {
            DIMENSION_LABELS.get(d, d): round(sum(v) / len(v), 1) for d, v in dim_scores.items()
        },
        "english_development": english_notes,
        "delivery_notes": delivery_notes[:8],
        "study_plan": study_plan,
        "improvement_vs_previous": improvement,
        "confidence_note": (
            "Competencies marked 'tentative' have little evidence (fewer than 2 scored answers). "
            "Treat them as leads to verify, not conclusions."
        ),
    }


def _recommended_questions(weak_comps: list[str], bank: list[dict[str, Any]],
                           already_used: list[str], limit: int = 4) -> list[dict[str, Any]]:
    used = set(already_used)
    out = []
    for c in weak_comps:
        for q in bank:
            if q.get("competency") == c and q["id"] not in used and len(out) < limit:
                out.append({"id": q["id"], "question_text": q["question_text"],
                            "competency": c, "difficulty": q.get("difficulty", "")})
                used.add(q["id"])
                break
    return out


def _english_goals(language_items: list[dict[str, Any]]) -> list[str]:
    goals = []
    issues = [(i.get("issue") or "").lower() for i in language_items]
    if any("fragment" in i for i in issues):
        goals.append("Practice turning fragments into complete sentences with a subject and verb.")
    if any("filler" in i for i in issues):
        goals.append("Replace filler words with short pauses; pause instead of saying 'um'.")
    if any("long" in i or "run-on" in i for i in issues):
        goals.append("Break sentences longer than ~25 words into two clear sentences.")
    if any("hedge" in i for i in issues):
        goals.append("Reduce hedging: say 'I will' instead of 'I might possibly'.")
    if any("word choice" in i or "vocabulary" in i for i in issues):
        goals.append("Learn 5 role-specific terms per week and use each once in practice.")
    while len(goals) < 3:
        goals.append("Record one 2-minute answer per day and review the transcript for clarity.")
    return goals[:5]


def _trend(current_session_id: str) -> list[dict[str, Any]]:
    out = []
    for s in persistence.list_sessions()[::-1]:  # oldest first
        evals = persistence.list_evaluations(s["id"])
        if not evals:
            continue
        avg = round(sum(e["overall_score"] for e in evals) / len(evals), 1)
        out.append({"session_id": s["id"], "created_at": s["created_at"], "avg_score": avg,
                    "mode": s["mode"], "difficulty": s["difficulty"]})
    return out


def _improvement_comparison(session_id: str, current_avg: Optional[float]) -> Optional[dict[str, Any]]:
    trend = _trend(session_id)
    prev = [t for t in trend if t["session_id"] != session_id]
    if not prev or current_avg is None:
        return None
    last = prev[-1]
    return {
        "previous_session_id": last["session_id"],
        "previous_avg": last["avg_score"],
        "current_avg": current_avg,
        "delta": round(current_avg - last["avg_score"], 1),
        "note": (
            "Change versus your most recent earlier session. Small samples move around; "
            "look at the competency evidence, not only the number."
        ),
    }


def report_to_html(report: dict[str, Any]) -> str:
    """Printable HTML (browser Print -> PDF). No external assets or fonts."""
    def esc(x: Any) -> str:
        return (str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    rows = ""
    for pq in report["per_question"]:
        ev = pq.get("evaluation") or {}
        gaps = "".join(f"<li>[{esc(g.get('kind','omission'))}] {esc(g.get('text',''))} "
                       f"<i>evidence: “{esc(g.get('evidence_quote',''))}”</i></li>"
                       for g in ev.get("gaps", []))
        strengths = "".join(f"<li>{esc(s.get('text',''))} <i>evidence: “{esc(s.get('evidence_quote',''))}”</i></li>"
                            for s in ev.get("strengths", []))
        rows += f"""
        <div class="q">
          <h3>Q: {esc(pq['question_text'])}</h3>
          <p class="meta">Type: {esc(pq['question_type'])} · Competency: {esc(pq['competency'])} ·
             Score: {esc(ev.get('overall_score', '—'))} · Time: {esc(round(pq.get('duration_seconds') or 0, 1))}s</p>
          <p><b>Your transcript:</b> {esc(pq.get('final_transcript') or '(skipped / not answered)')}</p>
          <p><b>Did well:</b></p><ul>{strengths or '<li>—</li>'}</ul>
          <p><b>Missing / incorrect:</b></p><ul>{gaps or '<li>—</li>'}</ul>
          <p><b>Suitable answer:</b> {esc(ev.get('model_answer', '—'))}</p>
        </div>"""

    weakest_parts = []
    for w in report["weakest_competencies"]:
        evidence = "tentative, little evidence" if w.get("tentative") else "%d answers" % w["evidence_count"]
        weakest_parts.append("<li>%s — avg %s (%s)</li>" % (esc(w["label"]), esc(w["avg_score"]), esc(evidence)))
    weakest = "".join(weakest_parts)
    strongest = "".join(f"<li>{esc(s['label'])} — avg {s['avg_score']}</li>"
                        for s in report["strongest_competencies"])
    goals = "".join(f"<li>{esc(g)}</li>" for g in report["english_development"]["practice_goals"])
    plan = "".join(f"<li>{esc(a)}</li>" for a in report["study_plan"]["actions"])

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Interview practice report</title>
<style>
  body {{ font-family: Georgia, 'Times New Roman', serif; margin: 2.2rem auto; max-width: 820px;
         color: #1c2733; line-height: 1.55; }}
  h1 {{ font-size: 1.5rem; border-bottom: 2px solid #1c2733; padding-bottom: .4rem; }}
  h2 {{ font-size: 1.12rem; margin-top: 1.6rem; }}
  .meta {{ color: #4a5866; font-size: .9rem; }}
  .score {{ font-size: 2.2rem; font-weight: 700; }}
  .q {{ border-left: 3px solid #7a94b8; padding: .2rem 0 .2rem .9rem; margin: 1.1rem 0; }}
  .disclaimer {{ background: #f2f5f9; padding: .8rem 1rem; border-radius: 6px; font-size: .92rem; }}
  ul {{ margin: .3rem 0 .8rem 1.2rem; }}
  @media print {{ body {{ margin: 0; }} }}
</style></head><body>
<h1>Interview practice report</h1>
<p class="meta">Session {esc(report['session']['id'])} · {esc(report['session']['mode'])} ·
difficulty {esc(report['session']['difficulty'])} ·
{esc(report['session']['created_at'][:19].replace('T', ' '))} (UTC) ·
{len(report['per_question'])} questions</p>
<p class="score">{esc(report['overall_score'] if report['overall_score'] is not None else '—')} / 100</p>
<div class="disclaimer">{esc(report['score_disclaimer'])}</div>

<h2>Strongest competencies</h2><ul>{strongest or '<li>—</li>'}</ul>
<h2>Weakest competencies &amp; recurring patterns</h2><ul>{weakest or '<li>—</li>'}</ul>
<p class="meta">{esc(report['confidence_note'])}</p>

<h2>English development</h2>
<p class="meta">{esc(report['english_development']['statement'])}</p>
<ul>{goals}</ul>

<h2>Recommended study plan</h2><ul>{plan}</ul>

<h2>Question-by-question review</h2>
{rows}
</body></html>"""
