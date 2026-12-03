"""Shared fixtures. External/local models are always mocked in tests.

DATA_DIR is redirected to a temp folder so tests never touch real user data.
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Make sure nothing touches the network or real models before fixtures run.
os.environ["MOCK_MODE"] = "false"

from app import config, persistence  # noqa: E402


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    monkeypatch.setattr(config, "DATA_DIR", data_dir)
    monkeypatch.setattr(config, "AUDIO_DIR", data_dir / "audio")
    monkeypatch.setattr(config, "MOCK_MODE", False)
    persistence.reset_connection_for_tests()
    yield monkeypatch
    persistence.reset_connection_for_tests()


@pytest.fixture()
def client(app_env):
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def good_eval_json():
    return {
        "dimension_scores": {
            "correctness": 80,
            "relevance_completeness": 75,
            "clarity_organization": 70,
            "examples_evidence": 65,
            "language": 60,
        },
        "strengths": [{"text": "Clear structure", "evidence_quote": "first I listen"}],
        "gaps": [{"text": "No measurable outcome", "evidence_quote": "we finished it", "kind": "omission"}],
        "corrections": [{"text": "The term is 'load balancer', not 'load balance'", "evidence_quote": "load balance"}],
        "model_answer": "A strong answer states context, action, and a measurable result.",
        "tips": ["Add a number to your result."],
        "language_feedback": [{"you_said": "we was working", "clearer_option": "we were working", "issue": "subject-verb agreement"}],
        "interpretation_note": "",
        "confidence": "high",
        "suggested_follow_up": "",
    }
