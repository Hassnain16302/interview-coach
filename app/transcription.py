"""Local speech-to-text via faster-whisper.

Design rules:
- Lazy import: faster-whisper is only imported when actually transcribing.
- CPU-only by default (int8 compute type), configurable threads.
- One model instance at most; optional unload after each transcription.
- Never downloads models: the model path must already exist on disk.
- Mock mode returns a canned transcript (for tests / demo only).
"""
from __future__ import annotations

import threading
import time
import wave
from pathlib import Path
from typing import Any, Optional

from . import config

_LOCK = threading.Lock()
_MODEL = None
_MODEL_KEY: Optional[str] = None
_IMPORT_ERROR: Optional[str] = None


class TranscriptionError(Exception):
    """Raised when transcription cannot proceed. Message is user-facing."""


def _resolve_model_dir() -> Path:
    """faster-whisper can take a HF cache snapshot dir or a plain local dir.

    Also verifies the folder actually contains a usable model file: Hugging Face
    cache folders copied between machines can end up with broken symlinks that
    look like 0-byte files — better to say so here than fail mysteriously later.
    """
    p = Path(config.WHISPER_MODEL_PATH)
    if p.exists():
        # HF cache layout: models--Systran--faster-whisper-base/snapshots/<hash>
        snaps = list((p / "snapshots").glob("*")) if (p / "snapshots").exists() else []
        target = snaps[0] if snaps else p
        if target.is_dir():
            model_files = [f for f in target.iterdir()
                           if f.is_file() and f.name.startswith("model") and f.name.endswith(".bin")]
            broken = []
            for f in target.iterdir():
                if not f.is_file():
                    continue
                try:
                    if f.stat().st_size == 0:
                        broken.append(f.name)
                except OSError:
                    broken.append(f.name + " (unreadable)")
            if not model_files:
                raise TranscriptionError(
                    f"Model folder found at: {target}\n"
                    "But no model.bin file is inside it.\n\n"
                    "Fix: point WHISPER_MODEL_PATH in .env at the folder that actually "
                    "contains model.bin (for an HF cache that is the "
                    "snapshots\\<hash> subfolder). Nothing is downloaded automatically."
                )
            if broken:
                raise TranscriptionError(
                    f"Model folder found at: {target}\n"
                    f"But these files are zero-byte or unreadable: {', '.join(broken)}\n\n"
                    "This usually means the Hugging Face cache was copied from another "
                    "machine and its file links broke.\n"
                    "Fix: copy the whole models--Systran--faster-whisper-base folder again "
                    "as REAL files (zip it on the source machine first, then extract here), "
                    "or re-download the model on this machine into the same cache folder."
                )
        return target
    raise TranscriptionError(
        f"Transcription model not found at: {p}\n\n"
        "Fix: set WHISPER_MODEL_PATH in .env to the folder that contains the "
        "faster-whisper-base files (the Hugging Face cache snapshot directory "
        "or any local copy). Nothing is downloaded automatically."
    )


def get_model():
    """Load the whisper model once, lazily. Caller must hold no lock."""
    global _MODEL, _MODEL_KEY, _IMPORT_ERROR
    key = f"{config.WHISPER_MODEL_PATH}|{config.WHISPER_DEVICE}|{config.WHISPER_COMPUTE_TYPE}|{config.WHISPER_THREADS}"
    if _MODEL is not None and _MODEL_KEY == key:
        return _MODEL
    try:
        from faster_whisper import WhisperModel  # lazy: heavy dependency
    except ImportError as e:
        _IMPORT_ERROR = str(e)
        raise TranscriptionError(
            "The 'faster-whisper' package is not installed in this Python environment.\n"
            "Fix: double-click run.bat again — it finishes the (large) voice download and "
            "keeps whatever is already installed. Until then, typed answers work fine.\n"
            f"(import error: {e})"
        ) from e
    except Exception as e:  # DLL-load failures etc. surface as various errors
        _IMPORT_ERROR = str(e)
        raise TranscriptionError(
            "The transcription library is installed but FAILED TO LOAD.\n"
            f"Underlying error: {e}\n\n"
            "Common cause: an interrupted package download left broken files.\n"
            "Fix: open Command Prompt in the interview-coach folder and run:\n"
            "  .venv\\Scripts\\python -m pip install --force-reinstall faster-whisper ctranslate2 av onnxruntime\n"
            "then try again. (This reinstalls only the voice packages.)"
        ) from e

    model_dir = _resolve_model_dir()
    with _LOCK:
        if _MODEL is not None and _MODEL_KEY == key:
            return _MODEL
        try:
            _MODEL = WhisperModel(
                str(model_dir),
                device=config.WHISPER_DEVICE,
                compute_type=config.WHISPER_COMPUTE_TYPE,
                cpu_threads=config.WHISPER_THREADS,
            )
        except Exception as e:  # pragma: no cover - depends on local install
            raise TranscriptionError(
                f"Could not load the transcription model from {model_dir}\n"
                f"Underlying error: {e}\n\n"
                "Fixes to try:\n"
                f"- Confirm the path in .env (WHISPER_MODEL_PATH).\n"
                f"- If compute type '{config.WHISPER_COMPUTE_TYPE}' is unsupported on this CPU, "
                "set WHISPER_COMPUTE_TYPE=int8 or default in .env.\n"
                "- Reinstall: pip install --force-reinstall faster-whisper"
            ) from e
        _MODEL_KEY = key
        return _MODEL


def unload_model() -> None:
    global _MODEL, _MODEL_KEY
    with _LOCK:
        _MODEL = None
        _MODEL_KEY = None


def _wav_duration_seconds(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as w:
            frames = w.getnframes()
            rate = w.getframerate() or 1
            return frames / float(rate)
    except Exception:
        return 0.0


def _decode_to_waveform(path: Path):
    """Decode any audio file to a 16 kHz mono float32 numpy waveform using plain PyAV.

    Why not let faster-whisper decode the file itself? Because some
    faster-whisper / PyAV version combinations crash with:
        TypeError: open() got an unexpected keyword argument 'metadata_errors'
    (faster-whisper passes metadata_errors= to av.open, which PyAV 19 does not
    accept). The plain av.open(file) call works on every PyAV release, and
    faster-whisper accepts a raw waveform instead of a file, so this decoder
    sidesteps the incompatibility completely.
    """
    import numpy as np

    try:
        import av
    except Exception as e:
        raise TranscriptionError(
            "The audio library 'av' (PyAV) could not be imported.\n"
            "Fix: run run.bat again, or: .venv\\Scripts\\python -m pip install --force-reinstall av\n"
            f"(import error: {e})"
        ) from e

    try:
        with av.open(str(path)) as container:
            if not container.streams.audio:
                raise TranscriptionError(
                    "No audio stream was found in the recording — it looks empty. "
                    "Please record again."
                )
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
            chunks: list = []
            for stream in container.streams.audio:
                for frame in container.decode(stream):
                    outs = resampler.resample(frame)
                    outs = outs if isinstance(outs, list) else [outs]
                    for out in outs:
                        if out is not None:
                            chunks.append(out.to_ndarray())
            try:  # flush the resampler (supported on modern PyAV)
                outs = resampler.resample(None)
                outs = outs if isinstance(outs, list) else [outs]
                for out in outs:
                    if out is not None:
                        chunks.append(out.to_ndarray())
            except Exception:
                pass
        if not chunks:
            raise TranscriptionError(
                "The recording contained no decodable audio — it looks empty or "
                "silently broken. Please record again."
            )
        return np.concatenate(chunks, axis=1)[0].astype(np.float32, copy=False)
    except TranscriptionError:
        raise
    except Exception as e:
        raise TranscriptionError(
            f"Audio decoding failed: {type(e).__name__}: {e}\n\n"
            "Your recording was kept for retry. Please try once more (re-record), "
            "and if it keeps failing run the transcription self-test on the Health screen."
        ) from e


def transcribe_file(audio_path: str | Path) -> dict[str, Any]:
    """Transcribe an audio file. Returns {text, duration_seconds, words, flags}.

    words: [{word, start, end, avg_logprob}]
    flags: possible transcription/pronunciation flags (low confidence words).
    These flags are NOT pronunciation grades — see README.
    """
    path = Path(audio_path)
    if not path.exists():
        raise TranscriptionError(f"Audio file not found: {path}")

    if config.MOCK_MODE:
        duration = _wav_duration_seconds(path) or 8.0
        return {
            "text": (
                "This is a mock transcript used when MOCK_MODE is enabled. "
                "It stands in for the answer so the interface and evaluation "
                "pipeline can be tested without loading any model."
            ),
            "duration_seconds": duration,
            "words": [],
            "flags": [],
            "mock": True,
        }

    model = get_model()
    try:
        # Decode with our version-proof shim, then hand faster-whisper the raw
        # waveform — this avoids its broken av.open(metadata_errors=...) path.
        waveform = _decode_to_waveform(path)
        segments, info = model.transcribe(
            waveform,
            beam_size=1,                 # cheapest reliable setting for CPU
            word_timestamps=True,
            vad_filter=True,             # skip long silence
            language=None,               # auto-detect; app targets English but stays tolerant
        )
        words: list[dict[str, Any]] = []
        text_parts: list[str] = []
        end_time = 0.0
        for seg in segments:
            text_parts.append(seg.text.strip())
            end_time = max(end_time, seg.end or 0.0)
            for w in seg.words or []:
                words.append({
                    "word": (w.word or "").strip(),
                    "start": round(w.start or 0.0, 2),
                    "end": round(w.end or 0.0, 2),
                    "avg_logprob": getattr(w, "avg_logprob", None) or getattr(seg, "avg_logprob", 0.0),
                })
        text = " ".join(t for t in text_parts if t).strip()
        duration = (end_time or getattr(info, "duration", 0)
                    or len(waveform) / 16000.0 or _wav_duration_seconds(path))

        # Conservative "possible transcription/pronunciation flag": only words
        # the recognizer itself was unsure about. Never a grade of the speaker.
        threshold = config.WHISPER_LOWPROB_THRESHOLD
        flags = [
            w["word"] for w in words
            if w["avg_logprob"] is not None and w["avg_logprob"] < threshold
        ]
        if config.WHISPER_UNLOAD_AFTER:
            unload_model()
        return {
            "text": text,
            "duration_seconds": round(float(duration), 2),
            "words": words,
            "flags": flags[:8],
            "mock": False,
        }
    except TranscriptionError:
        raise
    except Exception as e:
        raise TranscriptionError(
            f"Transcription failed while processing the recording: {type(e).__name__}: {e}\n\n"
            "Your recording was kept for retry (nothing was lost). Possible causes:\n"
            "- The audio could not be decoded (re-record and try once more).\n"
            "- Interrupted voice packages — run run.bat again to finish installing.\n"
            "- A full disk or out-of-memory condition on this PC.\n"
            "Run the transcription self-test on the Health screen to pinpoint it."
        ) from e


def transcribe_bytes(data: bytes, suffix: str = ".webm") -> dict[str, Any]:
    """Write bytes to a temp file, transcribe, then delete unless retention is on."""
    config.ensure_data_dir()
    ts = int(time.time() * 1000)
    keep_dir = config.AUDIO_DIR if config.RETAIN_AUDIO else config.DATA_DIR / "tmp_audio"
    keep_dir.mkdir(parents=True, exist_ok=True)
    path = keep_dir / f"answer-{ts}{suffix}"
    path.write_bytes(data)
    try:
        result = transcribe_file(path)
        result["audio_path"] = str(path) if config.RETAIN_AUDIO else ""
        return result
    finally:
        if not config.RETAIN_AUDIO:
            try:
                path.unlink()
            except OSError:
                pass


def is_configured() -> tuple[bool, str]:
    try:
        _resolve_model_dir()
        return True, "Transcription model folder found."
    except TranscriptionError as e:
        return False, str(e)
