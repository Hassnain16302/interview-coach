"""Environment and model health checks with concrete fixes.

Run standalone:  python -m app.health
"""
from __future__ import annotations

import json
import math
import struct
import tempfile
import time
import traceback
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any

from . import config, transcription


def check_ollama() -> dict[str, Any]:
    url = f"{config.OLLAMA_URL}/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        models = [m.get("name", "") for m in body.get("models", [])]
        wanted = config.OLLAMA_MODEL
        present = any(
            m == wanted or m.split(":")[0] == wanted.split(":")[0] for m in models
        )
        return {
            "id": "ollama",
            "label": "Ollama service (local LLM)",
            "ok": present,
            "detail": (
                f"Ollama is reachable. Model '{wanted}' is installed."
                if present else
                f"Ollama is reachable, but model '{wanted}' was NOT found. Installed: "
                + (", ".join(models) if models else "(none)")
            ),
            "fix": "" if present else (
                f"Fix: open a terminal and run  ollama pull {wanted}  if you want this model, "
                "or set OLLAMA_MODEL in .env to a model you already have (see 'ollama list'). "
                "This app never pulls a model by itself."
            ),
        }
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {
            "id": "ollama",
            "label": "Ollama service (local LLM)",
            "ok": False,
            "detail": f"Cannot reach Ollama at {config.OLLAMA_URL}: {e}",
            "fix": (
                "Fix: install Ollama from https://ollama.com (free), then start the Ollama "
                "app or run 'ollama serve' in a terminal. If it runs on another port, set "
                "OLLAMA_URL in .env (e.g. http://127.0.0.1:11434)."
            ),
        }


def check_whisper_model() -> dict[str, Any]:
    try:
        p = transcription._resolve_model_dir()
        files = [f.name for f in p.iterdir() if f.is_file()][:6]
        return {
            "id": "whisper_model",
            "label": "Transcription model folder (faster-whisper-base)",
            "ok": True,
            "detail": f"Found model folder: {p} (files: {', '.join(files) or '...'})",
            "fix": "",
        }
    except transcription.TranscriptionError as e:
        return {
            "id": "whisper_model",
            "label": "Transcription model folder (faster-whisper-base)",
            "ok": False,
            "detail": str(e),
            "fix": (
                "Fix: set WHISPER_MODEL_PATH in .env to your existing model folder. "
                "For an Hugging Face cache this looks like "
                "...\\models--Systran--faster-whisper-base\\snapshots\\<hash>. "
                "No download is performed automatically."
            ),
        }


def check_faster_whisper_package() -> dict[str, Any]:
    if config.MOCK_MODE:
        return {
            "id": "whisper_pkg",
            "label": "faster-whisper package",
            "ok": True,
            "detail": "Skipped: MOCK_MODE is enabled (demo/testing only).",
            "fix": "",
        }
    try:
        import faster_whisper  # noqa: F401
        return {
            "id": "whisper_pkg",
            "label": "faster-whisper package",
            "ok": True,
            "detail": "faster-whisper is installed.",
            "fix": "",
        }
    except ImportError:
        return {
            "id": "whisper_pkg",
            "label": "faster-whisper package",
            "ok": False,
            "detail": "The 'faster-whisper' Python package is not installed.",
            "fix": "Fix: activate your virtual environment and run  pip install -r requirements.txt",
        }


def check_data_dir() -> dict[str, Any]:
    try:
        p = config.ensure_data_dir()
        probe = p / ".write-test"
        probe.write_text("ok")
        probe.unlink()
        return {
            "id": "data_dir",
            "label": "Local data directory",
            "ok": True,
            "detail": f"Writable data directory: {p}",
            "fix": "",
        }
    except OSError as e:
        return {
            "id": "data_dir",
            "label": "Local data directory",
            "ok": False,
            "detail": f"Cannot write to data directory {config.DATA_DIR}: {e}",
            "fix": "Fix: set DATA_DIR in .env to a folder you can write to, e.g. DATA_DIR=D:\\interview-coach-data",
        }


def check_mock_mode() -> dict[str, Any]:
    return {
        "id": "mock_mode",
        "label": "Demo/mock mode",
        "ok": not config.MOCK_MODE,
        "detail": (
            "MOCK_MODE is ON — models are replaced with canned responses. "
            "For testing only; scores are meaningless."
            if config.MOCK_MODE else
            "MOCK_MODE is off (normal operation)."
        ),
        "fix": "Fix: set MOCK_MODE=false in .env for real sessions." if config.MOCK_MODE else "",
    }


def _make_sine_wav(path: Path, seconds: float = 1.5, freq: float = 440.0, rate: int = 16000) -> None:
    n = int(seconds * rate)
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(n)
    )
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def transcription_selftest() -> dict[str, Any]:
    """End-to-end local check: package import, model load, audio decode + recognition.

    Uses a generated test tone — no microphone, no internet. Slow first time
    (model load), fast afterwards.
    """
    started = time.time()
    if config.MOCK_MODE:
        return {"ok": True,
                "detail": "MOCK_MODE is on — real transcription is bypassed, so this test "
                          "cannot validate the speech model. Set MOCK_MODE=false in .env."}
    try:
        import faster_whisper
        pkg = getattr(faster_whisper, "__version__", "unknown")
    except Exception as e:
        return {
            "ok": False,
            "step": "import",
            "detail": f"The faster-whisper package could not be imported: {type(e).__name__}: {e}",
            "fix": "Run run.bat again (it finishes the voice download). Or run: "
                   ".venv\\Scripts\\python -m pip install --force-reinstall faster-whisper ctranslate2 av onnxruntime",
        }

    tmp = Path(tempfile.gettempdir()) / "coach-selftest.wav"
    try:
        _make_sine_wav(tmp)
    except OSError as e:
        return {"ok": False, "step": "tempfile",
                "detail": f"Could not write a temp file: {e}",
                "fix": "Check that the disk is not full and the temp folder is writable."}

    try:
        result = transcription.transcribe_file(tmp)
        dt = round(time.time() - started, 1)
        text = (result.get("text") or "").strip()
        return {
            "ok": True,
            "step": "full pipeline",
            "seconds": dt,
            "detail": (
                f"SUCCESS in {dt}s (faster-whisper {pkg}): the model loaded and a test "
                f"audio file was decoded and processed. Recognised text: "
                f"'{text[:60]}' — an empty result is normal for a test tone. "
                "If recording still fails in practice, the browser audio may be the "
                "difference: press Submit again, or re-record."
            ),
        }
    except transcription.TranscriptionError as e:
        dt = round(time.time() - started, 1)
        return {"ok": False, "step": "model/decode", "seconds": dt,
                "detail": str(e)}
    except Exception as e:  # pragma: no cover - defensive
        return {"ok": False, "step": "unexpected", "seconds": round(time.time() - started, 1),
                "detail": f"Unexpected failure: {type(e).__name__}: {e}",
                "traceback": traceback.format_exc(limit=8)}
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def run_all_checks() -> dict[str, Any]:
    checks = [
        check_ollama(),
        check_whisper_model(),
        check_faster_whisper_package(),
        check_data_dir(),
        check_mock_mode(),
    ]
    return {
        "all_ok": all(c["ok"] for c in checks),
        "checks": checks,
        "config": config.as_dict(),
    }


if __name__ == "__main__":  # pragma: no cover
    result = run_all_checks()
    for c in result["checks"]:
        mark = "OK " if c["ok"] else "FAIL"
        print(f"[{mark}] {c['label']}: {c['detail']}")
        if c["fix"]:
            print(f"       {c['fix']}")
    print("\nAll OK" if result["all_ok"] else "\nSome checks failed — see fixes above.")
