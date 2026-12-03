"""Configuration for the local interview coach.

All paths and endpoints are configurable via a .env file next to run.bat
(or environment variables). Nothing here downloads anything automatically.
"""
from __future__ import annotations

import os
from pathlib import Path

try:  # python-dotenv is optional at runtime; we degrade gracefully.
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    def load_dotenv(*_a, **_k):
        return False

# Project root = folder containing this app/ package.
ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

APP_NAME = "Local Interview Coach"
APP_VERSION = "1.0.0"


def _env(key: str, default: str) -> str:
    val = os.environ.get(key)
    return default if val is None or val == "" else val


def _env_bool(key: str, default: bool) -> bool:
    return _env(key, "true" if default else "false").strip().lower() in ("1", "true", "yes", "on")


def _env_int(key: str, default: int) -> int:
    try:
        return int(_env(key, str(default)))
    except ValueError:
        return default


# --- Server (localhost only by default; LAN exposure intentionally not offered) ---
APP_HOST = _env("APP_HOST", "127.0.0.1")
APP_PORT = _env_int("APP_PORT", 8756)

# --- Ollama (local LLM) ---
OLLAMA_URL = _env("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = _env("OLLAMA_MODEL", "PhysicsObsession/blaze-3b")
LLM_TIMEOUT_SECONDS = _env_int("LLM_TIMEOUT_SECONDS", 300)
LLM_NUM_CTX = _env_int("LLM_NUM_CTX", 2048)
LLM_TEMPERATURE = float(_env("LLM_TEMPERATURE", "0.2"))

# --- faster-whisper (local transcription) ---
# Resolution order (first existing wins):
#   1. WHISPER_MODEL_PATH from .env / environment (always respected as-is)
#   2. models/faster-whisper-base inside this app folder (guided download target)
#   3. the original Hugging Face cache location on this machine
# Nothing is ever re-downloaded by the app; app/setup_models.py does guided,
# user-confirmed first-run downloads only.
def _resolve_whisper_path() -> str:
    env_val = _env("WHISPER_MODEL_PATH", "")
    if env_val:
        return env_val
    local = ROOT / "models" / "faster-whisper-base"
    if local.is_dir():
        return str(local)
    return r"D:\HACKED\model-cache\huggingface\hub\models--Systran--faster-whisper-base"


WHISPER_MODEL_PATH = _resolve_whisper_path()
WHISPER_DEVICE = _env("WHISPER_DEVICE", "cpu")
WHISPER_COMPUTE_TYPE = _env("WHISPER_COMPUTE_TYPE", "int8")
WHISPER_THREADS = _env_int("WHISPER_THREADS", 4)
WHISPER_UNLOAD_AFTER = _env_bool("WHISPER_UNLOAD_AFTER", False)
WHISPER_LOWPROB_THRESHOLD = float(_env("WHISPER_LOWPROB_THRESHOLD", "-1.2"))

# --- Storage ---
DATA_DIR = Path(_env("DATA_DIR", str(ROOT / "data")))
RETAIN_AUDIO = _env_bool("RETAIN_AUDIO", False)  # keep raw audio only if user opts in
AUDIO_DIR = DATA_DIR / "audio"

# --- Recording limits (server-side guard; UI enforces too) ---
MAX_RECORDING_SECONDS = _env_int("MAX_RECORDING_SECONDS", 600)
MAX_AUDIO_UPLOAD_MB = _env_int("MAX_AUDIO_UPLOAD_MB", 25)
MIN_ANSWER_SECONDS = float(_env("MIN_ANSWER_SECONDS", "2.0"))
MIN_ANSWER_WORDS = _env_int("MIN_ANSWER_WORDS", 3)

# --- Demo/testing mode. NEVER on by default: replaces models with canned replies. ---
MOCK_MODE = _env_bool("MOCK_MODE", False)


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if RETAIN_AUDIO:
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def as_dict() -> dict:
    return {
        "app_name": APP_NAME,
        "app_version": APP_VERSION,
        "app_host": APP_HOST,
        "app_port": APP_PORT,
        "ollama_url": OLLAMA_URL,
        "ollama_model": OLLAMA_MODEL,
        "llm_timeout_seconds": LLM_TIMEOUT_SECONDS,
        "llm_num_ctx": LLM_NUM_CTX,
        "whisper_model_path": WHISPER_MODEL_PATH,
        "whisper_device": WHISPER_DEVICE,
        "whisper_compute_type": WHISPER_COMPUTE_TYPE,
        "whisper_threads": WHISPER_THREADS,
        "whisper_unload_after": WHISPER_UNLOAD_AFTER,
        "data_dir": str(DATA_DIR),
        "retain_audio": RETAIN_AUDIO,
        "max_recording_seconds": MAX_RECORDING_SECONDS,
        "max_audio_upload_mb": MAX_AUDIO_UPLOAD_MB,
        "mock_mode": MOCK_MODE,
    }
