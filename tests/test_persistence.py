"""Persistence: survive restarts, export, deletion, evaluation replacement."""
import csv
import io
import os

from app import persistence


def test_session_answer_eval_survive_reconnect(app_env, tmp_path):
    s = persistence.create_session("practice", "easy", 2, {}, ["q1", "q2"])
    a = persistence.save_answer(s["id"], "q1", 0, "hello world answer", "hello world answer", False)
    persistence.save_evaluation(a["id"], s["id"], 77.5,
                                [{"dimension": "correctness", "raw_score": 80, "weight": 45, "weighted_points": 36}],
                                {"strengths": [], "gaps": [], "model_answer": "m"})

    # simulate app restart
    persistence.reset_connection_for_tests()

    s2 = persistence.get_session(s["id"])
    assert s2 is not None and s2["mode"] == "practice"
    answers = persistence.list_answers(s["id"])
    assert len(answers) == 1
    assert answers[0]["original_transcript"] == "hello world answer"
    ev = persistence.get_evaluation_by_answer(answers[0]["id"])
    assert ev["overall_score"] == 77.5
    assert ev["payload"]["model_answer"] == "m"


def test_profile_persists(app_env):
    persistence.save_profile({"job_title": "Data Analyst", "completed": True})
    assert persistence.get_profile()["job_title"] == "Data Analyst"


def test_settings_weights_merge_with_defaults(app_env):
    persistence.save_settings({"weights": {"easy": {"correctness": 60}}})
    s = persistence.get_settings()
    assert s["weights"]["easy"]["correctness"] == 60
    assert s["weights"]["easy"]["language"] == 0  # untouched default preserved
    assert s["weights"]["advanced"]["correctness"] == 30


def test_replace_evaluation_keeps_one_row(app_env):
    s = persistence.create_session("mock", "intermediate", 1, {}, ["q1"])
    a = persistence.save_answer(s["id"], "q1", 0, "t", "t", False)
    persistence.save_evaluation(a["id"], s["id"], 50, [], {"x": 1})
    persistence.replace_evaluation(a["id"], s["id"], 80, [], {"x": 2})
    ev = persistence.get_evaluation_by_answer(a["id"])
    assert ev["overall_score"] == 80
    rows = persistence._db().execute("SELECT COUNT(*) c FROM evaluations").fetchone()
    assert rows["c"] == 1


def test_export_json_and_csv_contain_answers(app_env):
    s = persistence.create_session("practice", "easy", 1, {}, ["q1"])
    a = persistence.save_answer(s["id"], "q1", 0, "original words here", "corrected words here", True)
    persistence.save_evaluation(a["id"], s["id"], 66,
                                [{"dimension": "correctness", "raw_score": 70, "weight": 45, "weighted_points": 31.5}],
                                {"confidence": "medium"})
    data = persistence.export_all_json()
    assert data["sessions"][0]["answers"][0]["final_transcript"] == "corrected words here"
    assert data["sessions"][0]["answers"][0]["evaluation"]["overall_score"] == 66

    csv_text = persistence.export_answers_csv()
    rows = list(csv.reader(io.StringIO(csv_text)))
    assert rows[0][0] == "session_id"
    assert any("corrected words here" in ",".join(r) for r in rows)


def test_delete_all_clears_user_data(app_env):
    persistence.save_profile({"job_title": "X", "completed": True})
    s = persistence.create_session("practice", "easy", 1, {}, ["q1"])
    a = persistence.save_answer(s["id"], "q1", 0, "t", "t", False)
    persistence.save_evaluation(a["id"], s["id"], 50, [], {})
    persistence.delete_all_data()
    assert persistence.list_sessions() == []
    assert persistence.get_profile() == {"completed": False}
    assert persistence.list_answers(s["id"]) == []
    # seed bank file untouched
    assert (os.path.exists(os.path.join(os.path.dirname(__file__), "..", "data", "seed_questions.json")))


def test_corrections_stored(app_env):
    s = persistence.create_session("practice", "easy", 1, {}, ["q1"])
    a = persistence.save_answer(s["id"], "q1", 0, "t", "t", False)
    ev = persistence.save_evaluation(a["id"], s["id"], 50, [], {})
    persistence.save_correction(ev["id"], "I did mention the deadline")
    corr = persistence.list_corrections(ev["id"])
    assert corr and corr[0]["comment"] == "I did mention the deadline"
