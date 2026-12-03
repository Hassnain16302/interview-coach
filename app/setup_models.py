"""Guided first-run setup for the two local models this app needs.

Run by run.bat right after package install, or manually:

    .venv\\Scripts\\python.exe -m app.setup_models          (interactive)
    .venv\\Scripts\\python.exe -m app.setup_models --check  (status only)

Principles:
- NOTHING is downloaded without an explicit yes at the prompt.
- Everything it can download is free and local (Hugging Face speech model,
  Ollama + the LLM). It never touches any other remote service.
- The app itself never downloads anything at runtime; this script is the one
  guided place for first-time setup.
- It always exits 0 so a missing model never blocks the launcher — typed
  practice works without any model, and the Health page lists what is missing.

Stdlib-only on purpose: it must run even when the voice packages failed to
install on a bad connection.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models"
WHISPER_LOCAL = MODELS_DIR / "faster-whisper-base"      # guided-download target
WHISPER_LEGACY = r"D:\HACKED\model-cache\huggingface\hub\models--Systran--faster-whisper-base"
WHISPER_REPO = "Systran/faster-whisper-base"

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
MODEL_NAME = os.environ.get("OLLAMA_MODEL", "PhysicsObsession/blaze-3b")
OLLAMA_DOWNLOAD_PAGE = "https://ollama.com/download"

LINE = "=" * 60


def _say(msg: str = "") -> None:
    print(msg, flush=True)


def ask_yes_no(prompt: str, interactive: bool) -> bool:
    if not interactive:
        return False
    while True:
        try:
            answer = input(f"{prompt} [y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            _say("\nNo answer received - skipping (nothing downloaded).")
            return False
        if answer in ("y", "yes"):
            return True
        if answer in ("", "n", "no"):
            return False
        _say("Please answer y or n.")


# ---------------------------------------------------------------- whisper
def whisper_candidates() -> list[Path]:
    env_path = os.environ.get("WHISPER_MODEL_PATH", "").strip()
    out = []
    if env_path:
        out.append(Path(env_path))
    out.append(WHISPER_LOCAL)
    out.append(Path(WHISPER_LEGACY))
    return out


def is_whisper_model_dir(p: Path) -> bool:
    """Same shape the transcription loader accepts: HF snapshot with config+weights."""
    if not p.is_dir():
        return False
    if (p / "snapshots").is_dir():  # HF hub cache layout: use newest snapshot
        snaps = sorted((p / "snapshots").iterdir())
        if snaps and is_whisper_model_dir(snaps[-1]):
            return True
    has_config = (p / "config.json").is_file()
    has_weights = (p / "model.bin").is_file() or (p / "model.onnx").is_file()
    return has_config and has_weights


def find_whisper() -> Path | None:
    for cand in whisper_candidates():
        if is_whisper_model_dir(cand):
            return cand
    return None


def setup_whisper(interactive: bool) -> bool:
    _say(f"[1/2] Speech model (faster-whisper '{WHISPER_REPO}') for voice answers")
    found = find_whisper()
    if found:
        _say(f"  [ok] Found existing model: {found}")
        _say("       (nothing will be moved or re-downloaded)")
        return True

    _say("  [missing] No speech model found. Checked:")
    for cand in whisper_candidates():
        _say(f"            - {cand}")
    _say("  Without it you can still practise with TYPED answers.")
    if not ask_yes_no("  Download the free speech model now (~150 MB, one time)", interactive):
        _say("  [skip] Speech model not installed. You can re-run this any time:")
        _say("         .venv\\Scripts\\python.exe -m app.setup_models")
        return False

    try:
        from huggingface_hub import snapshot_download  # installed with faster-whisper
    except ImportError:
        _say("  [fail] The 'huggingface_hub' package is not installed yet.")
        _say("         Fix: let run.bat finish installing the VOICE packages first,")
        _say("         then re-run this script. (Typed practice works meanwhile.)")
        return False

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    _say(f"  Downloading to {WHISPER_LOCAL} ... (can take a few minutes)")
    try:
        snapshot_download(
            repo_id=WHISPER_REPO,
            local_dir=str(WHISPER_LOCAL),
            local_dir_use_symlinks=False,
        )
    except Exception as e:  # network hiccups, disk, whatever — report, never crash
        _say(f"  [fail] Download did not complete: {type(e).__name__}: {e}")
        _say("         Nothing is broken - re-run this script to try again.")
        return False

    if is_whisper_model_dir(WHISPER_LOCAL):
        _say("  [ok] Speech model installed.")
        _say("       It will be picked up automatically (no .env change needed).")
        return True
    _say("  [warn] Downloaded but the folder looks incomplete - re-run to finish.")
    return False


# ---------------------------------------------------------------- ollama
def _http_get_json(url: str, timeout: float = 3.0):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ollama_server_up() -> bool:
    try:
        _http_get_json(f"{OLLAMA_URL}/api/tags", timeout=2.5)
        return True
    except Exception:
        return False


def ollama_installed() -> tuple[bool, str]:
    exe = shutil.which("ollama")
    if exe:
        return True, exe
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    if local.is_file():
        return True, str(local)
    return False, ""


def model_installed() -> bool:
    try:
        tags = _http_get_json(f"{OLLAMA_URL}/api/tags", timeout=3.0)
    except Exception:
        return False
    want = MODEL_NAME.lower()
    for m in tags.get("models", []) or []:
        name = str(m.get("name", "")).lower()
        if name == want or name == want.split(":")[0] + ":latest" or name.split(":")[0] == want.split(":")[0]:
            return True
    return False


def setup_ollama(interactive: bool) -> bool:
    _say(f"[2/2] Ollama + language model '{MODEL_NAME}' (for instant evaluation feedback)")
    ok, exe = ollama_installed()
    if not ok:
        _say("  [missing] Ollama is not installed on this computer.")
        _say("            It is free and runs fully offline once installed.")
        if ask_yes_no("  Open the official Ollama download page in your browser", interactive):
            webbrowser.open(OLLAMA_DOWNLOAD_PAGE)
            _say("  1. Download and run the Windows installer from that page.")
            _say("  2. When it finishes, come back here.")
        else:
            _say(f"  Install it yourself from: {OLLAMA_DOWNLOAD_PAGE}")
        if ask_yes_no("  I have installed Ollama - check again now", interactive):
            ok, exe = ollama_installed()
        if not ok:
            _say("  [skip] Ollama still not found. Re-run this script after installing it.")
            return False

    if not ollama_server_up():
        _say("  [info] Ollama is installed but its background service is not responding.")
        _say("         Starting it now (a black 'ollama' window may appear - that is normal)...")
        try:
            if os.name == "nt":
                subprocess.Popen([exe or "ollama", "serve"],
                                 creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0)
            else:
                subprocess.Popen([exe or "ollama", "serve"])
        except Exception as e:
            _say(f"  Could not start it automatically: {e}")
        _say("  Waiting a few seconds for it to come up...")
        import time
        for _ in range(10):
            time.sleep(1.5)
            if ollama_server_up():
                break

    if not ollama_server_up():
        _say("  [warn] The Ollama service still is not answering. Start the Ollama")
        _say("         app from your Start menu, then re-run this script.")
        return False
    _say("  [ok] Ollama service is running.")

    if model_installed():
        _say(f"  [ok] Model '{MODEL_NAME}' is already installed - never re-downloaded.")
        return True

    _say(f"  [missing] Model '{MODEL_NAME}' is not in Ollama yet.")
    if not ask_yes_no(f"  Download it now with 'ollama pull {MODEL_NAME}'", interactive):
        _say("  [skip] Model not downloaded. Later, run:")
        _say(f"         ollama pull {MODEL_NAME}")
        return False

    _say(f"  Running: ollama pull {MODEL_NAME}  (this can take a while on a slow link)")
    try:
        proc = subprocess.run([exe or "ollama", "pull", MODEL_NAME], check=False)
        if proc.returncode == 0 and model_installed():
            _say("  [ok] Language model installed.")
            return True
        _say("  [warn] The pull did not finish. Re-run this script to try again -")
        _say("         'ollama pull' resumes where it stopped.")
        return False
    except Exception as e:
        _say(f"  [fail] Could not run the pull: {e}")
        _say(f"         You can run it yourself in a terminal:  ollama pull {MODEL_NAME}")
        return False


def main(argv: list[str]) -> int:
    interactive = "--check" not in argv and sys.stdin is not None and sys.stdin.isatty()
    _say(LINE)
    _say("  Local Interview Coach - guided model setup")
    _say("  Everything here is free and stays on this computer.")
    _say("  Nothing is downloaded without asking you first.")
    _say(LINE)
    _say()
    whisper_ok = setup_whisper(interactive)
    _say()
    ollama_ok = setup_ollama(interactive)
    _say()
    _say(LINE)
    _say("  Summary")
    _say(f"    Speech model : {'READY' if whisper_ok else 'NOT READY (typed answers still work)'}")
    _say(f"    LLM model    : {'READY' if ollama_ok else 'NOT READY (answers save, evaluation shows a fix)'}")
    if not (whisper_ok and ollama_ok):
        _say("  Re-run this any time:  python -m app.setup_models")
    _say(LINE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
