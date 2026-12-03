"""No-data-loss error handling: failures never eat the user's transcript or audio."""
import json

import pytest

from app import config, evaluation, persistence, transcription


def _start_session(client):
    r = client.post("/api/session/start", json={
        "mode": "practice", "difficulty": "easy", "question_count": 2,
    })
    assert r.status_code == 200
    return r.json()


def test_evaluation_failure_preserves_transcript(app_env, monkeypatch, client):
    session = _start_session(client)

    def always_broken(prompt, system=None, timeout=None):
        raise evaluation.EvaluationError("Cannot reach Ollama at http://127.0.0.1:11434 — fix: start Ollama")

    monkeypatch.setattr(evaluation, "call_ollama", always_broken)

    sub = client.post(f"/api/session/{session['session']['id']}/submit",
                      data={"text": "my carefully spoken answer about the topic", "duration_seconds": "12"})
    assert sub.status_code == 200
    aid = sub.json()["answer_id"]

    ev = client.post(f"/api/session/{session['session']['id']}/answer/{aid}/evaluate",
                     json={"transcript": "my carefully spoken answer about the topic"})
    assert ev.status_code == 502
    assert "Ollama" in ev.json()["detail"] or "ollama" in ev.json()["detail"].lower()

    # transcript must still be stored
    answers = persistence.list_answers(session["session"]["id"])
    assert answers[0]["original_transcript"] == "my carefully spoken answer about the topic"

    # retry works after the "model" comes back
    def works_now(prompt, system=None, timeout=None):
        return json.dumps({
            "dimension_scores": {"correctness": 70, "relevance_completeness": 70,
                                 "clarity_organization": 70, "examples_evidence": 70, "language": 70},
            "strengths": [], "gaps": [], "corrections": [], "model_answer": "m",
            "tips": [], "language_feedback": [], "interpretation_note": "",
            "confidence": "high", "suggested_follow_up": "",
        })

    monkeypatch.setattr(evaluation, "call_ollama", works_now)
    ev2 = client.post(f"/api/session/{session['session']['id']}/answer/{aid}/evaluate",
                      json={"transcript": "my carefully spoken answer about the topic"})
    assert ev2.status_code == 200
    assert ev2.json()["evaluation"]["overall_score"] > 0


def test_short_recording_gets_re_record_prompt_not_zero(app_env, monkeypatch, client):
    monkeypatch.setattr(config, "MOCK_MODE", True)  # canned transcript path
    monkeypatch.setattr(transcription.config, "MOCK_MODE", True)
    session = _start_session(client)
    # simulate an empty/silent recording: mock transcript of 2 words
    def tiny(*a, **k):
        return {"text": "uh um", "duration_seconds": 0.8, "words": [], "flags": [], "mock": True}

    monkeypatch.setattr(transcription, "transcribe_bytes", tiny)
    r = client.post(f"/api/session/{session['session']['id']}/submit",
                    files={"audio": ("a.webm", b"\x00" * 32, "audio/webm")},
                    data={"duration_seconds": "0.8"})
    assert r.status_code == 200
    body = r.json()
    assert body["too_short"] is True
    assert "re-record" in body["message"].lower()
    # no answer row -> no misleading zero score
    assert persistence.list_answers(session["session"]["id"]) == []


def test_transcription_failure_keeps_audio_for_retry(app_env, monkeypatch, client):
    session = _start_session(client)

    def broken(audio_bytes, suffix=".webm"):
        raise transcription.TranscriptionError(
            "The 'faster-whisper' package is not installed in this Python environment.\nFix: pip install -r requirements.txt")

    monkeypatch.setattr(transcription, "transcribe_bytes", broken)
    r = client.post(f"/api/session/{session['session']['id']}/submit",
                    files={"audio": ("a.webm", b"\x01" * 64, "audio/webm")},
                    data={"duration_seconds": "5"})
    assert r.status_code == 500
    body = r.json()
    assert body["error"] == "transcription_failed"
    assert body["audio_id"]
    assert "faster-whisper" in body["detail"]

    # the recording survived for retry
    audio_id = body["audio_id"]
    def fixed(path):
        return {"text": "a recovered spoken answer about my experience", "duration_seconds": 9,
                "words": [], "flags": [], "mock": False}

    monkeypatch.setattr(transcription, "transcribe_file", fixed)
    r2 = client.post(f"/api/session/{session['session']['id']}/retry-transcribe/{audio_id}")
    assert r2.status_code == 200
    assert "recovered" in r2.json()["transcript"]


def test_ollama_unreachable_gives_clear_diagnostic(app_env, monkeypatch):
    monkeypatch.setattr(config, "OLLAMA_URL", "http://127.0.0.1:9")  # closed port
    with pytest.raises(evaluation.EvaluationError) as exc:
        evaluation.call_ollama("hello")
    msg = str(exc.value)
    assert "ollama" in msg.lower()
    assert "fix" in msg.lower() or "start" in msg.lower()
    assert "transcript is saved" in msg.lower()


def test_mock_interview_hides_model_answer_until_submission(app_env, monkeypatch, client):
    monkeypatch.setattr(config, "MOCK_MODE", True)
    monkeypatch.setattr(transcription.config, "MOCK_MODE", True)
    session = _start_session(client)
    q = session["question"]
    assert q["model_answer"] == ""
    assert q["expected_key_points"] == []

    # session endpoint also hides it
    state = client.get(f"/api/session/{session['session']['id']}").json()
    assert state["question"]["model_answer"] == ""

    qid = q["id"]
    full = client.get(f"/api/questions/{qid}").json()
    assert full["model_answer"] == "", "full question must stay hidden before submission"

    sub = client.post(f"/api/session/{session['session']['id']}/submit",
                      data={"text": "I worked with my team and we delivered on time", "duration_seconds": "20"})
    aid = sub.json()["answer_id"]
    ev = client.post(f"/api/session/{session['session']['id']}/answer/{aid}/evaluate",
                     json={"transcript": "I worked with my team and we delivered on time"})
    assert ev.status_code == 200
    assert ev.json()["evaluation"]["model_answer"], "model answer revealed only after submission"
    # and now the bank detail endpoint may reveal it too
    full2 = client.get(f"/api/questions/{qid}").json()
    assert full2["model_answer"]


def test_hints_disabled_in_mock_mode(app_env, monkeypatch, client):
    monkeypatch.setattr(config, "MOCK_MODE", True)
    session = _start_session(client)
    session["session"]["mode"]  # sanity
    # force a mock-mode session by editing the stored session's mode
    persistence.update_session(session["session"]["id"], mode="mock")
    r = client.post(f"/api/session/{session['session']['id']}/hint")
    assert r.status_code == 403
    # but allowed in practice
    persistence.update_session(session["session"]["id"], mode="practice")
    r2 = client.post(f"/api/session/{session['session']['id']}/hint")
    assert r2.status_code == 200
    assert isinstance(r2.json()["hint"], list)
