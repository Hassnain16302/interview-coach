"""Local Interview Coach — FastAPI backend.

Binds to 127.0.0.1 by default. In normal practice this app makes NO outbound
network requests: the only network traffic is the browser talking to this
local server, plus the local Ollama API. Optional web research runs solely on
explicit user action.

Untrusted input (recorded answers, imported question text) is stored and
displayed as data only, and is wrapped in explicit data tags when sent to the
local grader.
"""
from __future__ import annotations

import json
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from . import config, evaluation, health, persistence, reports, research, transcription
from .questions import QuestionBank
from .schemas import CorrectionIn, EvaluateIn, ProfileIn, SessionStartIn, question_full, question_public

app = FastAPI(title=config.APP_NAME, version=config.APP_VERSION, docs_url="/api/docs", redoc_url=None)
bank = QuestionBank()

STATIC_DIR = config.ROOT / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# in-memory store for audio awaiting retry after a transcription failure
_PENDING_AUDIO: dict[str, str] = {}


# ---------------------------------------------------------------- utilities
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _log(message: str) -> None:
    """Append a line to data/server-errors.log (support/debug aid)."""
    try:
        config.ensure_data_dir()
        with open(config.DATA_DIR / "server-errors.log", "a", encoding="utf-8") as f:
            f.write(f"[{_now_iso()}] {message}\n")
    except OSError:
        pass


def _log_error(where: str, exc: BaseException) -> None:
    """Append full error detail to data/server-errors.log (support/debug aid)."""
    try:
        config.ensure_data_dir()
        with open(config.DATA_DIR / "server-errors.log", "a", encoding="utf-8") as f:
            f.write(f"\n[{_now_iso()}] {where}: {type(exc).__name__}: {exc}\n")
            f.write("".join(traceback.format_exception(exc)))
    except OSError:
        pass


def _progress(session: dict[str, Any]) -> dict[str, Any]:
    answers = persistence.list_answers(session["id"])
    answered = len(answers)
    total = len(session["question_ids"])
    idx = min(answered, total - 1) if total else 0
    return {
        "answered": answered,
        "total": total,
        "current_index": idx,
        "current_question_id": session["question_ids"][idx] if answered < total else None,
        "complete": answered >= total,
    }


def _current_question_public(session: dict[str, Any]) -> Optional[dict[str, Any]]:
    p = _progress(session)
    if p["complete"]:
        return None
    q = bank.by_id(p["current_question_id"])
    return question_public(q) if q else None


def _prior_summary(session_id: str) -> str:
    evals = persistence.list_evaluations(session_id)
    if not evals:
        return ""
    scores = [e["overall_score"] for e in evals]
    comps: dict[str, list[float]] = {}
    for e in evals:
        for bd in e["breakdown"]:
            comps.setdefault(bd["dimension"], []).append(bd["raw_score"])
    weak = sorted(((sum(v) / len(v), k) for k, v in comps.items()))[:2]
    return (
        f"{len(evals)} previous answers this session, average {sum(scores)/len(scores):.0f}/100. "
        "Weaker dimensions so far: " + ", ".join(f"{k} ({s:.0f})" for s, k in weak)
    )


def _weak_competencies(limit: int = 4) -> list[str]:
    """Lowest average-scoring competencies across all past sessions."""
    scores: dict[str, list[float]] = {}
    for s in persistence.list_sessions():
        qmap = {q["id"]: q for q in bank.all_questions()}
        for e in persistence.list_evaluations(s["id"]):
            comp = (qmap.get(e.get("question_id", "")) or {}).get("competency", "general")
            scores.setdefault(comp, []).append(e["overall_score"])
    ranked = sorted(((sum(v) / len(v), k) for k, v in scores.items() if len(v) >= 1))
    return [k for _, k in ranked[:limit]]


def _missed_question_ids() -> list[str]:
    """Questions previously skipped or scoring below 60 (for repeat practice)."""
    out = []
    for s in persistence.list_sessions():
        for a in persistence.list_answers(s["id"]):
            ev = persistence.get_evaluation_by_answer(a["id"])
            if a["skipped"] or (ev and ev["overall_score"] < 60):
                out.append(a["question_id"])
    return out


def _answer_payload(a: dict[str, Any]) -> dict[str, Any]:
    ev = persistence.get_evaluation_by_answer(a["id"])
    return {
        "id": a["id"],
        "question_id": a["question_id"],
        "position": a["position"],
        "original_transcript": a["original_transcript"],
        "final_transcript": a["final_transcript"],
        "edited_by_user": bool(a["edited_by_user"]),
        "duration_seconds": a["duration_seconds"],
        "skipped": bool(a["skipped"]),
        "follow_up_question": a.get("follow_up_question", ""),
        "follow_up_transcript": a.get("follow_up_transcript", ""),
        "evaluated": ev is not None,
        "score": ev["overall_score"] if ev else None,
    }


# ---------------------------------------------------------------- pages
@app.get("/", response_class=HTMLResponse)
def index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"),
                        headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- status / profile
@app.get("/api/status")
def status() -> dict[str, Any]:
    profile = persistence.get_profile()
    return {
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "mock_mode": config.MOCK_MODE,
        "profile_completed": bool(profile.get("completed")),
        "local_only": True,
        "privacy": (
            "Audio, transcripts, answers and reports stay on this computer. "
            "Normal practice makes no internet requests. Optional web research "
            "runs only when you explicitly trigger it, and only fetches the URL you provide."
        ),
    }


@app.get("/api/profile")
def get_profile() -> dict[str, Any]:
    return persistence.get_profile()


@app.post("/api/profile")
def save_profile(profile: ProfileIn) -> dict[str, Any]:
    return persistence.save_profile(profile.model_dump())


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    return health.run_all_checks()


@app.post("/api/health/transcription-selftest")
def api_transcription_selftest() -> dict[str, Any]:
    """One-click diagnosis: import -> model load -> decode -> recognise. No network."""
    result = health.transcription_selftest()
    if not result.get("ok"):
        _log_error("transcription-selftest", RuntimeError(result.get("detail", "")))
    return result


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    s = persistence.get_settings()
    s["runtime"] = config.as_dict()
    return s


@app.post("/api/settings")
def save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    allowed = {}
    if "weights" in payload and isinstance(payload["weights"], dict):
        weights = {}
        for diff in ("easy", "intermediate", "advanced"):
            src = payload["weights"].get(diff)
            if isinstance(src, dict):
                weights[diff] = {
                    k: max(0.0, min(100.0, float(src.get(k, 0))))
                    for k in evaluation.REQUIRED_DIMS
                }
        allowed["weights"] = weights
    for flag in ("behavioral_weight_boost", "retain_audio"):
        if flag in payload:
            allowed[flag] = bool(payload[flag])
    return persistence.save_settings(allowed)


# ---------------------------------------------------------------- questions
@app.get("/api/questions")
def list_questions() -> dict[str, Any]:
    return {"questions": [question_public(q).model_dump() for q in bank.all_questions()],
            "competencies": bank.competencies()}


@app.get("/api/questions/{qid}")
def get_question(qid: str) -> dict[str, Any]:
    """Full question detail (incl. model answer) ONLY after it has been answered.

    This keeps mock-interview integrity: no model answer before submission.
    """
    q = bank.by_id(qid)
    if not q:
        raise HTTPException(404, "Question not found")
    answered = False
    for s in persistence.list_sessions():
        for a in persistence.list_answers(s["id"]):
            if a["question_id"] == qid:
                answered = True
                break
        if answered:
            break
    return question_full(q).model_dump() if answered else question_public(q).model_dump()


@app.post("/api/import/questions")
def import_questions(payload: dict[str, Any]) -> dict[str, Any]:
    entries = payload.get("questions") or []
    stored = research.import_manual(entries, bank)
    return {"imported": [question_public(q).model_dump() for q in stored], "count": len(stored)}


@app.post("/api/research/url")
def research_url(payload: dict[str, Any]) -> dict[str, Any]:
    """Optional free web research. USER-INITIATED ONLY. Never runs otherwise."""
    url = (payload.get("url") or "").strip()
    if not url:
        raise HTTPException(400, "Provide a URL to fetch once.")
    try:
        return research.research_from_url(url, bank, auto_import=bool(payload.get("auto_import")))
    except research.ResearchError as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------- sessions
@app.post("/api/session/start")
def session_start(body: SessionStartIn) -> dict[str, Any]:
    if body.mode == "review":
        raise HTTPException(400, "Use /api/sessions to review past sessions.")
    target = list(body.target_competencies)
    if body.mode == "targeted" and not target:
        target = _weak_competencies()
    exclude: set[str] = set()
    if body.mode == "targeted" and body.repeat_missed_topics:
        # repeating previously missed topics is intentional, so do not exclude them
        pass
    questions = bank.select(
        count=body.question_count,
        mode=body.mode,
        difficulty=body.difficulty,
        mix=body.mix or None,
        target_competencies=target or None,
        role_domain=body.role_domain,
        exclude_ids=exclude,
    )
    if not questions:
        raise HTTPException(400, "No questions available for that selection. Import questions or broaden the mix.")
    session = persistence.create_session(
        mode=body.mode,
        difficulty=body.difficulty,
        question_count=len(questions),
        mix=body.mix,
        question_ids=[q["id"] for q in questions],
    )
    return {
        "session": session,
        "progress": _progress(session),
        "question": question_public(questions[0]).model_dump(),
        "target_competencies": target,
    }


@app.get("/api/session/{sid}")
def session_get(sid: str) -> dict[str, Any]:
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    return {
        "session": session,
        "progress": _progress(session),
        "question": _current_question_public(session),
        "answers": [_answer_payload(a) for a in persistence.list_answers(sid)],
    }


@app.post("/api/session/{sid}/submit")
async def session_submit(
    sid: str,
    audio: Optional[UploadFile] = File(None),
    text: str = Form(""),
    duration_seconds: float = Form(0.0),
) -> dict[str, Any]:
    """Submit a spoken (or typed) answer for the current question.

    Returns the ORIGINAL transcript so the user can correct transcription
    errors before evaluation. Nothing advances until evaluate or skip.
    """
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    if session["status"] not in ("active", "paused"):
        raise HTTPException(400, "This session is closed.")
    progress = _progress(session)
    if progress["complete"]:
        raise HTTPException(400, "All questions in this session are already answered.")

    original = ""
    final_duration = float(duration_seconds or 0)
    audio_path = ""
    flags: list[str] = []
    mock = False

    typed = (text or "").strip()
    if typed:
        original = typed[:6000]
    elif audio is not None:
        data = await audio.read()
        max_bytes = config.MAX_AUDIO_UPLOAD_MB * 1024 * 1024
        if len(data) > max_bytes:
            raise HTTPException(413, f"Audio larger than {config.MAX_AUDIO_UPLOAD_MB} MB. Record a shorter answer.")
        suffix = Path(audio.filename or "answer.webm").suffix or ".webm"
        audio_id = uuid.uuid4().hex[:10]
        try:
            result = transcription.transcribe_bytes(data, suffix=suffix)
        except transcription.TranscriptionError as e:
            _log_error("submit/transcribe", e)
            # Preserve the audio for retry instead of losing the recording.
            config.ensure_data_dir()
            keep = config.DATA_DIR / "tmp_audio"
            keep.mkdir(parents=True, exist_ok=True)
            keep_path = keep / f"retry-{audio_id}{suffix}"
            keep_path.write_bytes(data)
            _PENDING_AUDIO[audio_id] = str(keep_path)
            return JSONResponse(
                status_code=500,
                content={
                    "error": "transcription_failed",
                    "detail": str(e),
                    "audio_id": audio_id,
                    "fix": "Fix the issue above, then call /api/session/%s/retry-transcribe with this audio_id, "
                           "or type your answer instead." % sid,
                },
            )
        except Exception as e:  # never leak a bare 'Internal Server Error' here
            _log_error("submit/transcribe unexpected", e)
            config.ensure_data_dir()
            keep = config.DATA_DIR / "tmp_audio"
            keep.mkdir(parents=True, exist_ok=True)
            keep_path = keep / f"retry-{audio_id}{suffix}"
            try:
                keep_path.write_bytes(data)
                _PENDING_AUDIO[audio_id] = str(keep_path)
            except OSError:
                pass
            return JSONResponse(
                status_code=500,
                content={
                    "error": "transcription_failed",
                    "detail": (
                        f"Unexpected error during transcription: {type(e).__name__}: {e}\n"
                        "Full detail was saved to data\\server-errors.log. "
                        "Run the transcription self-test on the Health screen, and/or "
                        "type your answer meanwhile."
                    ),
                    "audio_id": audio_id,
                },
            )
        original = result["text"]
        final_duration = result.get("duration_seconds") or final_duration
        audio_path = result.get("audio_path", "")
        flags = result.get("flags", [])
        mock = bool(result.get("mock"))
    else:
        raise HTTPException(400, "Provide recorded audio or typed text.")

    # Too-short / silent recording: ask to re-record instead of scoring zero.
    words = len(original.split())
    if words < config.MIN_ANSWER_WORDS or (final_duration and final_duration < config.MIN_ANSWER_SECONDS and not typed):
        return {
            "too_short": True,
            "transcript": original,
            "message": (
                f"Only {words} word(s) / {final_duration:.1f}s detected. "
                "This looks like an empty or unusable recording — please re-record or type your answer. "
                "No score was given."
            ),
        }

    qid = session["question_ids"][progress["current_index"]]
    q = bank.by_id(qid) or {}
    follow_up = ""
    if q.get("follow_up") and session["mode"] in ("practice", "mock"):
        follow_up = q["follow_up"]

    answer = persistence.save_answer(
        session_id=sid,
        question_id=qid,
        position=progress["current_index"],
        original_transcript=original,
        final_transcript=original,
        edited_by_user=False,
        audio_path=audio_path,
        duration_seconds=final_duration,
        follow_up_question=follow_up,
        skipped=False,
    )
    if audio_path and not config.RETAIN_AUDIO:
        persistence.update_answer(answer["id"], audio_path="")

    return {
        "answer_id": answer["id"],
        "transcript": original,
        "original_transcript": original,
        "duration_seconds": final_duration,
        "word_count": words,
        "follow_up_question": follow_up,
        "possible_pronunciation_flags": [
            f"'{w}' — low recognizer confidence. Possible transcription/pronunciation flag only; "
            "NOT a pronunciation or accent grade."
            for w in flags
        ],
        "mock": mock or config.MOCK_MODE,
        "message": "Review the transcript, correct any transcription errors, then press Submit for evaluation.",
    }


@app.post("/api/session/{sid}/answer/{aid}/followup-audio")
async def session_followup_audio(sid: str, aid: str, audio: UploadFile = File(...)) -> dict[str, Any]:
    """Transcribe a spoken follow-up answer and store it on the answer row."""
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    answer = persistence.get_answer(aid)
    if not answer or answer["session_id"] != sid:
        raise HTTPException(404, "Answer not found")
    data = await audio.read()
    max_bytes = config.MAX_AUDIO_UPLOAD_MB * 1024 * 1024
    if len(data) > max_bytes:
        raise HTTPException(413, "Audio too large.")
    suffix = Path(audio.filename or "followup.webm").suffix or ".webm"
    try:
        result = transcription.transcribe_bytes(data, suffix=suffix)
    except transcription.TranscriptionError as e:
        raise HTTPException(500, f"Follow-up transcription failed: {e}")
    text = (result.get("text") or "").strip()
    if len(text.split()) < config.MIN_ANSWER_WORDS:
        return {"transcript": "", "too_short": True,
                "message": "Follow-up recording looks empty — record again or skip."}
    persistence.update_answer(aid, follow_up_transcript=text[:3000])
    return {"transcript": text, "too_short": False}


@app.post("/api/session/{sid}/retry-transcribe/{audio_id}")
def retry_transcribe(sid: str, audio_id: str) -> dict[str, Any]:
    path = _PENDING_AUDIO.get(audio_id)
    if not path or not Path(path).exists():
        raise HTTPException(404, "Stored recording not found — please record again.")
    try:
        result = transcription.transcribe_file(path)
    except transcription.TranscriptionError as e:
        raise HTTPException(500, str(e))
    return {
        "transcript": result["text"],
        "duration_seconds": result.get("duration_seconds", 0),
        "word_count": len(result["text"].split()),
        "message": "Review the transcript, correct errors, then submit for evaluation.",
    }


@app.post("/api/session/{sid}/answer/{aid}/evaluate")
def session_evaluate(sid: str, aid: str, body: EvaluateIn) -> dict[str, Any]:
    """Evaluate the (possibly user-corrected) transcript. One local LLM call."""
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    answer = persistence.get_answer(aid)
    if not answer or answer["session_id"] != sid:
        raise HTTPException(404, "Answer not found")

    final_text = (body.transcript or "").strip()[:6000]
    if not final_text:
        raise HTTPException(400, "Transcript is empty — re-record or type your answer.")
    edited = body.edited_by_user or final_text != answer["original_transcript"]
    fu_input = (body.follow_up_transcript or "").strip()[:3000]
    if fu_input:
        persistence.update_answer(aid, follow_up_transcript=fu_input)
    follow_up_text = fu_input or (answer.get("follow_up_transcript") or "").strip()
    combined = final_text + (f"\n[Follow-up answer] {follow_up_text}" if follow_up_text else "")

    q = bank.by_id(answer["question_id"]) or {"question_text": answer["question_id"],
                                              "question_type": "technical",
                                              "expected_key_points": [], "evaluation_rubric": ""}
    t0 = time.monotonic()
    _log(f"evaluate start: session={sid} answer={aid} difficulty={session['difficulty']} "
         f"chars={len(combined)}")
    try:
        result = evaluation.evaluate_answer(
            question=q,
            transcript=combined,
            difficulty=session["difficulty"],
            profile=persistence.get_profile(),
            prior_summary=_prior_summary(sid),
        )
    except evaluation.EvaluationError as e:
        # Transcript is already stored; nothing is lost.
        _log_error(f"evaluate failed after {time.monotonic() - t0:.0f}s (answer {aid})", e)
        raise HTTPException(502, f"{e}")
    except Exception as e:  # never fail silently
        _log_error(f"evaluate unexpected after {time.monotonic() - t0:.0f}s (answer {aid})", e)
        raise HTTPException(
            502,
            f"Unexpected grader error: {type(e).__name__}: {e}. "
            "Your transcript is saved. Full detail was written to data\\server-errors.log.",
        )
    _log(f"evaluate done in {time.monotonic() - t0:.0f}s (answer {aid}) "
         f"score={result['overall_score']}")

    delivery = evaluation.delivery_indicators(
        combined, float(answer.get("duration_seconds") or 0),
        whisper_flags=[],
    )
    result["delivery"] = delivery

    persistence.update_answer(aid, final_transcript=final_text, edited_by_user=1 if edited else 0)
    ev = persistence.save_evaluation(
        answer_id=aid,
        session_id=sid,
        overall_score=result["overall_score"],
        breakdown=result["breakdown"],
        payload={k: v for k, v in result.items() if k != "breakdown"},
        provisional=result.get("provisional", False),
    )

    progress = _progress(session)
    next_question = _current_question_public(session)
    if progress["complete"]:
        persistence.update_session(sid, status="completed", ended_at=_now_iso(),
                                   total_seconds=_session_wall_seconds(session))

    return {
        "evaluation_id": ev["id"],
        "evaluation": result,
        "question": question_full(q).model_dump(),
        "next_question": next_question.model_dump() if next_question else None,
        "progress": _progress(session),
        "session_complete": progress["complete"],
    }


@app.post("/api/session/{sid}/skip")
def session_skip_current(sid: str) -> dict[str, Any]:
    """Skip without recording anything (no answer row content)."""
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    progress = _progress(session)
    if progress["complete"]:
        raise HTTPException(400, "Nothing left to skip.")
    qid = session["question_ids"][progress["current_index"]]
    q = bank.by_id(qid) or {}
    answer = persistence.save_answer(
        session_id=sid, question_id=qid, position=progress["current_index"],
        original_transcript="", final_transcript="", edited_by_user=False, skipped=True,
    )
    progress = _progress(session)
    if progress["complete"]:
        persistence.update_session(sid, status="completed", ended_at=_now_iso(),
                                   total_seconds=_session_wall_seconds(session))
    next_question = _current_question_public(session)
    return {
        "answer_id": answer["id"],
        "question": question_public(q).model_dump() if q else None,
        "progress": progress,
        "next_question": next_question.model_dump() if next_question else None,
        "session_complete": progress["complete"],
        "note": "Skipped. The question may appear again in targeted practice.",
    }


@app.post("/api/session/{sid}/hint")
def session_hint(sid: str) -> dict[str, Any]:
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    if session["mode"] == "mock":
        raise HTTPException(403, "Hints are disabled in mock interview mode.")
    progress = _progress(session)
    if progress["complete"]:
        raise HTTPException(400, "Session complete.")
    q = bank.by_id(progress["current_question_id"]) or {}
    points = q.get("expected_key_points", []) or []
    return {
        "hint": points[:2],
        "note": "Hints show part of what a strong answer should cover. The full rubric stays hidden until you submit.",
    }


@app.post("/api/session/{sid}/answer/{aid}/correct")
def session_correct(sid: str, aid: str, body: CorrectionIn) -> dict[str, Any]:
    """'I disagree / correct evaluation' — store the correction, optionally re-grade."""
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    answer = persistence.get_answer(aid)
    if not answer or answer["session_id"] != sid:
        raise HTTPException(404, "Answer not found")
    ev = persistence.get_evaluation_by_answer(aid)
    if not ev:
        raise HTTPException(400, "Evaluate the answer first.")

    persistence.save_correction(ev["id"], body.comment)
    payload = dict(ev["payload"])
    payload["user_disagreement"] = body.comment[:1000]

    old_score, old_breakdown, old_prov = ev["overall_score"], ev["breakdown"], ev.get("provisional", False)

    if body.re_evaluate:
        q = bank.by_id(answer["question_id"]) or {"question_text": answer["question_id"],
                                                  "question_type": "technical",
                                                  "expected_key_points": [], "evaluation_rubric": ""}
        combined = (answer["final_transcript"] or answer["original_transcript"] or "")
        fu = (answer.get("follow_up_transcript") or "").strip()
        if fu:
            combined += f"\n[Follow-up answer] {fu}"
        try:
            result = evaluation.evaluate_answer(
                question=q, transcript=combined, difficulty=session["difficulty"],
                profile=persistence.get_profile(), prior_summary=_prior_summary(sid),
                user_disagreement=body.comment,
            )
            result["delivery"] = payload.get("delivery", {})
            result["user_disagreement"] = body.comment[:1000]
            result["re_evaluated"] = True
            ev = persistence.replace_evaluation(
                answer_id=aid, session_id=sid,
                overall_score=result["overall_score"], breakdown=result["breakdown"],
                payload={k: v for k, v in result.items() if k != "breakdown"},
                provisional=result.get("provisional", False),
            )
            return {"evaluation_id": ev["id"], "evaluation": result, "re_evaluated": True}
        except evaluation.EvaluationError as e:
            payload["re_evaluated"] = False
            persistence.replace_evaluation(
                answer_id=aid, session_id=sid, overall_score=old_score,
                breakdown=old_breakdown, payload=payload, provisional=old_prov,
            )
            raise HTTPException(502, f"Re-evaluation failed, your correction was stored. {e}")

    payload["re_evaluated"] = False
    ev = persistence.replace_evaluation(
        answer_id=aid, session_id=sid, overall_score=old_score,
        breakdown=old_breakdown, payload=payload, provisional=old_prov,
    )
    return {"evaluation_id": ev["id"], "re_evaluated": False, "note": "Correction stored with the evaluation."}


@app.post("/api/session/{sid}/pause")
def session_pause(sid: str) -> dict[str, Any]:
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    persistence.update_session(sid, status="paused")
    return {"status": "paused", "note": "Paused safely. Open this session again to resume."}


@app.post("/api/session/{sid}/resume")
def session_resume(sid: str) -> dict[str, Any]:
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    persistence.update_session(sid, status="active")
    return {"status": "active"}


@app.post("/api/session/{sid}/end")
def session_end(sid: str) -> dict[str, Any]:
    session = persistence.get_session(sid)
    if not session:
        raise HTTPException(404, "Session not found")
    persistence.update_session(sid, status="completed", ended_at=_now_iso(),
                               total_seconds=_session_wall_seconds(session))
    return {"status": "completed", "report_url": f"/api/session/{sid}/report"}


def _session_wall_seconds(session: dict[str, Any]) -> float:
    try:
        start = datetime.fromisoformat(session["started_at"])
        return round((datetime.now(timezone.utc) - start).total_seconds(), 1)
    except Exception:
        return 0.0


# ---------------------------------------------------------------- sessions list / reports
@app.get("/api/sessions")
def sessions_list() -> dict[str, Any]:
    out = []
    for s in persistence.list_sessions():
        answers = persistence.list_answers(s["id"])
        evals = persistence.list_evaluations(s["id"])
        avg = round(sum(e["overall_score"] for e in evals) / len(evals), 1) if evals else None
        out.append({
            "id": s["id"], "created_at": s["created_at"], "mode": s["mode"],
            "difficulty": s["difficulty"], "status": s["status"],
            "question_count": s["question_count"], "answered": len(answers),
            "avg_score": avg,
        })
    return {"sessions": out}


@app.delete("/api/session/{sid}")
def session_delete(sid: str) -> dict[str, Any]:
    if not persistence.get_session(sid):
        raise HTTPException(404, "Session not found")
    persistence.delete_session(sid)
    return {"deleted": sid}


@app.get("/api/session/{sid}/report")
def session_report(sid: str) -> dict[str, Any]:
    try:
        return reports.build_session_report(sid, bank.all_questions())
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/session/{sid}/report.html", response_class=HTMLResponse)
def session_report_html(sid: str) -> HTMLResponse:
    try:
        report = reports.build_session_report(sid, bank.all_questions())
    except ValueError as e:
        raise HTTPException(404, str(e))
    return HTMLResponse(reports.report_to_html(report))


# ---------------------------------------------------------------- export / privacy / deletion
@app.get("/api/export")
def export_data(format: str = "json") -> Response:
    if format == "csv":
        return Response(
            persistence.export_answers_csv(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=interview-coach-answers.csv"},
        )
    return Response(
        json.dumps(persistence.export_all_json(), ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": "attachment; filename=interview-coach-export.json"},
    )


@app.delete("/api/data")
def delete_all() -> dict[str, Any]:
    persistence.delete_all_data()
    return {
        "deleted": True,
        "note": "All local sessions, answers, evaluations, audio, profile and settings were deleted. "
                "The built-in question bank is untouched.",
    }


@app.get("/api/privacy")
def privacy() -> dict[str, Any]:
    return {
        "statement": [
            "Audio, transcripts, profile data, answers and reports are stored only on this computer "
            f"under: {config.DATA_DIR}",
            "Normal practice sessions make no internet requests. There is no analytics, telemetry, "
            "remote font, CDN or external script in this app.",
            "The local LLM is Ollama at " + config.OLLAMA_URL + " (your own machine). "
            "Audio is transcribed locally with faster-whisper.",
            "Optional web research runs only when you press the research/import button, "
            "fetches only the URL you provide, and stores source URLs and dates with imported questions.",
            "Temporary audio is deleted right after transcription unless you enable audio retention "
            "in settings. Use 'Delete all data' in settings to erase everything.",
        ],
        "retain_audio": config.RETAIN_AUDIO,
        "data_dir": str(config.DATA_DIR),
    }


# ---------------------------------------------------------------- root runner
def main() -> None:  # pragma: no cover
    import uvicorn
    print(f"{config.APP_NAME} v{config.APP_VERSION}")
    print(f"Open http://{config.APP_HOST}:{config.APP_PORT} in your browser.")
    print("This server is local-only (bound to " + config.APP_HOST + "). Ctrl+C to stop.")
    uvicorn.run(app, host=config.APP_HOST, port=config.APP_PORT, log_level="info")


if __name__ == "__main__":  # pragma: no cover
    main()
