"""SQLite persistence for profile, sessions, answers, evaluations, settings.

Everything stays in a single local database file under DATA_DIR. No network,
no analytics. All deletion/export controls operate on this store.
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from . import config

_LOCK = threading.Lock()
_CONN: Optional[sqlite3.Connection] = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    question_count INTEGER NOT NULL,
    mix TEXT NOT NULL,
    question_ids TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT,
    ended_at TEXT,
    total_seconds REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS answers (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    original_transcript TEXT DEFAULT '',
    final_transcript TEXT DEFAULT '',
    edited_by_user INTEGER DEFAULT 0,
    audio_path TEXT DEFAULT '',
    duration_seconds REAL DEFAULT 0,
    follow_up_question TEXT DEFAULT '',
    follow_up_transcript TEXT DEFAULT '',
    skipped INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evaluations (
    id TEXT PRIMARY KEY,
    answer_id TEXT NOT NULL UNIQUE,
    session_id TEXT NOT NULL,
    overall_score REAL NOT NULL,
    breakdown TEXT NOT NULL,
    payload TEXT NOT NULL,
    provisional INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS corrections (
    id TEXT PRIMARY KEY,
    evaluation_id TEXT NOT NULL,
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_answers_session ON answers(session_id);
CREATE INDEX IF NOT EXISTS idx_eval_session ON evaluations(session_id);
"""


def _db() -> sqlite3.Connection:
    global _CONN
    if _CONN is None:
        config.ensure_data_dir()
        _CONN = sqlite3.connect(str(config.DATA_DIR / "coach.db"), check_same_thread=False)
        _CONN.row_factory = sqlite3.Row
        _CONN.executescript(SCHEMA)
    return _CONN


def reset_connection_for_tests() -> None:
    """Close the shared connection so tests can point DATA_DIR elsewhere."""
    global _CONN
    with _LOCK:
        if _CONN is not None:
            _CONN.close()
            _CONN = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


# ---------------- profile ----------------
def get_profile() -> dict[str, Any]:
    row = _db().execute("SELECT data FROM profile WHERE id = 1").fetchone()
    return json.loads(row["data"]) if row else {"completed": False}


def save_profile(profile: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        _db().execute(
            "INSERT INTO profile (id, data) VALUES (1, ?) "
            "ON CONFLICT(id) DO UPDATE SET data = excluded.data",
            (json.dumps(profile, ensure_ascii=False),),
        )
        _db().commit()
    return profile


# ---------------- settings ----------------
DEFAULT_WEIGHTS = {
    "easy": {
        "correctness": 45, "relevance_completeness": 25, "clarity_organization": 20,
        "examples_evidence": 10, "language": 0,
    },
    "intermediate": {
        "correctness": 35, "relevance_completeness": 20, "clarity_organization": 20,
        "examples_evidence": 15, "language": 10,
    },
    "advanced": {
        "correctness": 30, "relevance_completeness": 20, "clarity_organization": 20,
        "examples_evidence": 15, "language": 15,
    },
}

DEFAULT_SETTINGS = {
    "weights": DEFAULT_WEIGHTS,
    "behavioral_weight_boost": True,  # shift weight toward evidence for behavioral questions
    "retain_audio": config.RETAIN_AUDIO,
}


def get_settings() -> dict[str, Any]:
    out = dict(DEFAULT_SETTINGS)
    for row in _db().execute("SELECT key, value FROM settings").fetchall():
        try:
            out[row["key"]] = json.loads(row["value"])
        except json.JSONDecodeError:
            out[row["key"]] = row["value"]
    # merge weights defensively so new dimensions never break old rows
    w = out.get("weights") or {}
    merged = {}
    for diff, base in DEFAULT_WEIGHTS.items():
        merged[diff] = {**base, **(w.get(diff) or {})}
    out["weights"] = merged
    return out


def save_settings(settings: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        for key, value in settings.items():
            _db().execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)),
            )
        _db().commit()
    return get_settings()


# ---------------- sessions ----------------
def create_session(mode: str, difficulty: str, question_count: int,
                   mix: dict[str, int], question_ids: list[str]) -> dict[str, Any]:
    sid = _new_id()
    now = _now()
    with _LOCK:
        _db().execute(
            "INSERT INTO sessions (id, created_at, updated_at, mode, difficulty, question_count,"
            " mix, question_ids, status, started_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (sid, now, now, mode, difficulty, question_count, json.dumps(mix),
             json.dumps(question_ids), "active", now),
        )
        _db().commit()
    return get_session(sid)


def get_session(session_id: str) -> Optional[dict[str, Any]]:
    row = _db().execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    return _row_to_session(row) if row else None


def _row_to_session(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["mix"] = json.loads(d["mix"])
    d["question_ids"] = json.loads(d["question_ids"])
    return d


def list_sessions() -> list[dict[str, Any]]:
    rows = _db().execute("SELECT * FROM sessions ORDER BY created_at DESC").fetchall()
    return [_row_to_session(r) for r in rows]


def update_session(session_id: str, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _LOCK:
        _db().execute(f"UPDATE sessions SET {cols} WHERE id = ?", (*fields.values(), session_id))
        _db().commit()


def delete_session(session_id: str) -> None:
    with _LOCK:
        _db().execute("DELETE FROM evaluations WHERE session_id = ?", (session_id,))
        _db().execute("DELETE FROM answers WHERE session_id = ?", (session_id,))
        _db().execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        _db().commit()


# ---------------- answers & evaluations ----------------
def save_answer(session_id: str, question_id: str, position: int,
                original_transcript: str, final_transcript: str,
                edited_by_user: bool, audio_path: str = "",
                duration_seconds: float = 0, follow_up_question: str = "",
                follow_up_transcript: str = "", skipped: bool = False) -> dict[str, Any]:
    aid = _new_id()
    with _LOCK:
        _db().execute(
            "INSERT INTO answers (id, session_id, question_id, position, original_transcript,"
            " final_transcript, edited_by_user, audio_path, duration_seconds, follow_up_question,"
            " follow_up_transcript, skipped, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, session_id, question_id, position, original_transcript, final_transcript,
             1 if edited_by_user else 0, audio_path, duration_seconds, follow_up_question,
             follow_up_transcript, 1 if skipped else 0, _now()),
        )
        _db().commit()
    return get_answer(aid)


def get_answer(answer_id: str) -> Optional[dict[str, Any]]:
    row = _db().execute("SELECT * FROM answers WHERE id = ?", (answer_id,)).fetchone()
    return dict(row) if row else None


def list_answers(session_id: str) -> list[dict[str, Any]]:
    rows = _db().execute(
        "SELECT * FROM answers WHERE session_id = ? ORDER BY position, created_at", (session_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def update_answer(answer_id: str, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _LOCK:
        _db().execute(f"UPDATE answers SET {cols} WHERE id = ?", (*fields.values(), answer_id))
        _db().commit()


def save_evaluation(answer_id: str, session_id: str, overall_score: float,
                    breakdown: list[dict[str, Any]], payload: dict[str, Any],
                    provisional: bool = False) -> dict[str, Any]:
    eid = _new_id()
    with _LOCK:
        _db().execute(
            "INSERT INTO evaluations (id, answer_id, session_id, overall_score, breakdown,"
            " payload, provisional, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (eid, answer_id, session_id, overall_score, json.dumps(breakdown),
             json.dumps(payload, ensure_ascii=False), 1 if provisional else 0, _now()),
        )
        _db().commit()
    return get_evaluation_by_answer(answer_id)


def replace_evaluation(answer_id: str, session_id: str, overall_score: float,
                       breakdown: list[dict[str, Any]], payload: dict[str, Any],
                       provisional: bool = False) -> dict[str, Any]:
    """Replace any existing evaluation for this answer (used by re-evaluation)."""
    with _LOCK:
        _db().execute("DELETE FROM evaluations WHERE answer_id = ?", (answer_id,))
        _db().commit()
    return save_evaluation(answer_id, session_id, overall_score, breakdown, payload, provisional)


def get_evaluation_by_answer(answer_id: str) -> Optional[dict[str, Any]]:
    row = _db().execute("SELECT * FROM evaluations WHERE answer_id = ?", (answer_id,)).fetchone()
    return _row_to_eval(row) if row else None


def get_evaluation(evaluation_id: str) -> Optional[dict[str, Any]]:
    row = _db().execute("SELECT * FROM evaluations WHERE id = ?", (evaluation_id,)).fetchone()
    return _row_to_eval(row) if row else None


def _row_to_eval(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["breakdown"] = json.loads(d["breakdown"])
    d["payload"] = json.loads(d["payload"])
    d["provisional"] = bool(d["provisional"])
    return d


def list_evaluations(session_id: str) -> list[dict[str, Any]]:
    rows = _db().execute(
        "SELECT e.*, a.question_id, a.position FROM evaluations e "
        "JOIN answers a ON a.id = e.answer_id WHERE e.session_id = ? ORDER BY a.position, e.created_at",
        (session_id,),
    ).fetchall()
    return [_row_to_eval(r) for r in rows]


def save_correction(evaluation_id: str, comment: str) -> dict[str, Any]:
    cid = _new_id()
    with _LOCK:
        _db().execute(
            "INSERT INTO corrections (id, evaluation_id, comment, created_at) VALUES (?,?,?,?)",
            (cid, evaluation_id, comment, _now()),
        )
        _db().commit()
    return {"id": cid, "evaluation_id": evaluation_id, "comment": comment}


def list_corrections(evaluation_id: str) -> list[dict[str, Any]]:
    rows = _db().execute(
        "SELECT * FROM corrections WHERE evaluation_id = ? ORDER BY created_at", (evaluation_id,)
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------- export / deletion ----------------
def export_all_json() -> dict[str, Any]:
    sessions = []
    for s in list_sessions():
        answers = []
        for a in list_answers(s["id"]):
            ev = get_evaluation_by_answer(a["id"])
            if ev:
                ev["corrections"] = list_corrections(ev["id"])
            a["evaluation"] = ev
            answers.append(a)
        s["answers"] = answers
        sessions.append(s)
    return {
        "exported_at": _now(),
        "profile": get_profile(),
        "settings": get_settings(),
        "sessions": sessions,
    }


def export_answers_csv() -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "session_id", "created_at", "mode", "difficulty", "question_id", "position",
        "skipped", "duration_seconds", "original_transcript", "final_transcript",
        "overall_score", "correctness", "relevance_completeness", "clarity_organization",
        "examples_evidence", "language", "confidence", "provisional",
    ])
    for s in list_sessions():
        for a in list_answers(s["id"]):
            ev = get_evaluation_by_answer(a["id"]) or {}
            dims = {bd["dimension"]: bd["raw_score"] for bd in ev.get("breakdown", [])}
            payload = ev.get("payload", {})
            writer.writerow([
                s["id"], s["created_at"], s["mode"], s["difficulty"], a["question_id"], a["position"],
                a["skipped"], a["duration_seconds"], a["original_transcript"], a["final_transcript"],
                ev.get("overall_score", ""), dims.get("correctness", ""), dims.get("relevance_completeness", ""),
                dims.get("clarity_organization", ""), dims.get("examples_evidence", ""),
                dims.get("language", ""), payload.get("confidence", ""), ev.get("provisional", ""),
            ])
    return buf.getvalue()


def delete_all_data() -> None:
    """Erase every user record. The seed question bank file is untouched."""
    config.ensure_data_dir()
    with _LOCK:
        _db().execute("DELETE FROM evaluations")
        _db().execute("DELETE FROM corrections")
        _db().execute("DELETE FROM answers")
        _db().execute("DELETE FROM sessions")
        _db().execute("DELETE FROM profile")
        _db().execute("DELETE FROM settings")
        _db().commit()
    if config.AUDIO_DIR.exists():
        for f in config.AUDIO_DIR.glob("*"):
            try:
                f.unlink()
            except OSError:
                pass
