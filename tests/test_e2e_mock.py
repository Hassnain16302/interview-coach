"""End-to-end session flow with fully mocked models (no network, no real LLM/whisper)."""
import pytest

from app import config, persistence


@pytest.fixture()
def mock_client(app_env, monkeypatch):
    monkeypatch.setattr(config, "MOCK_MODE", True)
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        yield c


def test_full_session_flow(mock_client):
    c = mock_client

    # 1) profile
    r = c.post("/api/profile", json={
        "job_title": "Data Analyst", "industry": "Banking", "seniority": "Mid level (2–5 years)",
        "country_region": "Pakistan", "interview_types": ["technical", "behavioral"], "completed": True,
    })
    assert r.status_code == 200

    # 2) start a mock-interview session
    r = c.post("/api/session/start", json={
        "mode": "mock", "difficulty": "intermediate", "question_count": 3,
        "mix": {"behavioral": 1, "technical": 2},
    })
    assert r.status_code == 200
    data = r.json()
    sid = data["session"]["id"]
    q1 = data["question"]
    assert q1["model_answer"] == "" and q1["expected_key_points"] == []

    # 3) answer question 1 by typing (voice path is the same endpoint)
    r = c.post(f"/api/session/{sid}/submit",
               data={"text": "In my last project I organised the team checklist and we delivered one day early.",
                     "duration_seconds": "35"})
    assert r.status_code == 200
    sub = r.json()
    assert sub["original_transcript"].startswith("In my last project")
    aid = sub["answer_id"]

    # follow-up may be requested; answer it inline via evaluate payload
    r = c.post(f"/api/session/{sid}/answer/{aid}/evaluate",
               json={"transcript": sub["transcript"], "follow_up_transcript": "I would delegate earlier next time."})
    assert r.status_code == 200
    ev = r.json()
    assert ev["evaluation"]["overall_score"] >= 0
    assert ev["evaluation"]["model_answer"], "model answer appears only now"
    assert ev["question"]["model_answer"], "key points/rubric revealed after submission"
    assert ev["next_question"] is not None
    assert ev["next_question"]["model_answer"] == ""

    # 4) skip question 2
    r = c.post(f"/api/session/{sid}/skip")
    assert r.status_code == 200
    assert r.json()["progress"]["answered"] == 2

    # 5) answer question 3 and finish
    r = c.post(f"/api/session/{sid}/submit",
               data={"text": "I measure success with a primary metric and guardrails.", "duration_seconds": "18"})
    aid3 = r.json()["answer_id"]
    r = c.post(f"/api/session/{sid}/answer/{aid3}/evaluate",
               json={"transcript": "I measure success with a primary metric and guardrails."})
    assert r.json()["session_complete"] is True

    # 6) report
    rep = c.get(f"/api/session/{sid}/report").json()
    assert rep["overall_score"] is not None
    assert len(rep["per_question"]) == 3
    assert rep["score_disclaimer"] and "NOT a prediction" in rep["score_disclaimer"]
    assert rep["english_development"]["practice_goals"]
    assert rep["study_plan"]["actions"]
    skipped = [pq for pq in rep["per_question"] if pq["skipped"]]
    assert len(skipped) == 1

    # printable HTML report renders
    html = c.get(f"/api/session/{sid}/report.html")
    assert html.status_code == 200
    assert "Interview practice report" in html.text

    # 7) disagreement + re-evaluation
    r = c.post(f"/api/session/{sid}/answer/{aid}/correct",
               json={"comment": "The grader missed that I gave a concrete result.", "re_evaluate": True})
    assert r.status_code == 200
    assert r.json()["re_evaluated"] is True
    stored = persistence.get_evaluation_by_answer(aid)
    assert stored["payload"]["user_disagreement"]

    # 8) export contains the session
    js = c.get("/api/export?format=json").json()
    assert any(s["id"] == sid for s in js["sessions"])
    csv_text = c.get("/api/export?format=csv").text
    assert "Data" not in csv_text  # sanity: csv is rows, not JSON
    assert sid in csv_text

    # 9) history lists it, then deletion works
    sessions = c.get("/api/sessions").json()["sessions"]
    assert any(s["id"] == sid for s in sessions)
    assert c.delete(f"/api/session/{sid}").status_code == 200
    assert not any(s["id"] == sid for s in c.get("/api/sessions").json()["sessions"])


def test_mock_flow_never_exposes_model_answer_before_submit(mock_client):
    c = mock_client
    r = c.post("/api/session/start", json={"mode": "mock", "difficulty": "easy", "question_count": 1})
    q = r.json()["question"]
    assert q["model_answer"] == ""
    assert q["evaluation_rubric"] == ""
    # the bank endpoint agrees before submission
    assert c.get(f"/api/questions/{q['id']}").json()["model_answer"] == ""


def test_pause_and_resume(mock_client):
    c = mock_client
    sid = c.post("/api/session/start", json={"mode": "practice", "difficulty": "easy", "question_count": 2}).json()["session"]["id"]
    assert c.post(f"/api/session/{sid}/pause").json()["status"] == "paused"
    state = c.get(f"/api/session/{sid}").json()
    assert state["question"] is not None
    assert c.post(f"/api/session/{sid}/resume").json()["status"] == "active"
    assert c.post(f"/api/session/{sid}/end").json()["status"] == "completed"
    assert c.get(f"/api/session/{sid}/report").status_code == 200


def test_targeted_mode_uses_history_weaknesses(mock_client):
    c = mock_client
    # build some history first
    sid = c.post("/api/session/start", json={"mode": "practice", "difficulty": "easy", "question_count": 1}).json()["session"]["id"]
    r = c.post(f"/api/session/{sid}/submit", data={"text": "short but valid answer text", "duration_seconds": "10"})
    c.post(f"/api/session/{sid}/answer/{r.json()['answer_id']}/evaluate",
           json={"transcript": "short but valid answer text"})
    # targeted start should not error and returns a session
    r = c.post("/api/session/start", json={"mode": "targeted", "difficulty": "easy",
                                           "question_count": 2, "repeat_missed_topics": True})
    assert r.status_code == 200
    assert len(r.json()["session"]["question_ids"]) == 2


def test_delete_all_data_endpoint(mock_client):
    c = mock_client
    c.post("/api/session/start", json={"mode": "practice", "difficulty": "easy", "question_count": 1})
    r = c.delete("/api/data")
    assert r.status_code == 200 and r.json()["deleted"] is True
    assert c.get("/api/sessions").json()["sessions"] == []
    assert c.get("/api/questions").json()["questions"], "seed bank survives deletion"


def test_privacy_and_status_endpoints(mock_client):
    c = mock_client
    st = c.get("/api/status").json()
    assert st["local_only"] is True and "no internet requests" in st["privacy"]
    pv = c.get("/api/privacy").json()
    assert any("127.0.0.1" in s or "this computer" in s for s in pv["statement"])
