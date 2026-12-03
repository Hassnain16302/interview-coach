"""Regression tests: audio decoding must not rely on faster-whisper's av.open call.

faster-whisper 1.2.x calls av.open(..., metadata_errors=...), which PyAV 19
rejects with: TypeError: open() got an unexpected keyword argument 'metadata_errors'.
The app decodes audio itself and passes a raw waveform to the model instead.
These tests need the 'av' and 'numpy' packages (part of the voice install).
"""
import importlib.util
import math
import struct
import wave
from pathlib import Path

import pytest

from app import transcription

HAS_AV = importlib.util.find_spec("av") is not None and importlib.util.find_spec("numpy") is not None
pytestmark = pytest.mark.skipif(not HAS_AV, reason="av/numpy not installed (voice packages)")


def _make_wav(path: Path, seconds: float = 1.0, rate: int = 16000) -> None:
    n = int(seconds * rate)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(
            struct.pack("<h", int(10000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(n)
        ))


def test_decode_waveform_produces_mono_float32(app_env, tmp_path):
    wav = tmp_path / "tone.wav"
    _make_wav(wav, seconds=1.0)
    audio = transcription._decode_to_waveform(wav)
    import numpy as np
    assert isinstance(audio, np.ndarray)
    assert audio.dtype == np.float32
    assert abs(len(audio) / 16000.0 - 1.0) < 0.05  # ~1 second of 16 kHz audio


def test_transcribe_file_passes_waveform_not_path(app_env, tmp_path, monkeypatch):
    """The model must receive a decoded waveform — never a file path — so the
    broken faster-whisper decoding code path is never executed."""
    import numpy as np

    class FakeInfo:
        duration = 1.0

    class FakeModel:
        def __init__(self):
            self.inputs = []

        def transcribe(self, audio, **kw):
            self.inputs.append(audio)
            return iter(()), FakeInfo()

    fake = FakeModel()
    monkeypatch.setattr(transcription, "get_model", lambda: fake)

    wav = tmp_path / "tone.wav"
    _make_wav(wav)
    result = transcription.transcribe_file(wav)

    assert len(fake.inputs) == 1
    assert isinstance(fake.inputs[0], np.ndarray), "model must get a waveform, not a path"
    assert not isinstance(fake.inputs[0], (str, bytes))
    assert result["duration_seconds"] > 0.5


def test_empty_audio_gives_clear_error_not_crash(app_env, tmp_path, monkeypatch):
    class FakeModel:
        def transcribe(self, audio, **kw):
            return iter(()), type("I", (), {"duration": 0.0})()

    monkeypatch.setattr(transcription, "get_model", lambda: FakeModel())
    wav = tmp_path / "empty.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"")
    with pytest.raises(transcription.TranscriptionError):
        transcription.transcribe_file(wav)


def test_fw_style_call_is_the_known_bug(app_env, tmp_path):
    """Document the root cause: the faster-whisper-style av.open call is what
    used to crash. If a future PyAV accepts it again, this test just passes."""
    av = pytest.importorskip("av")
    wav = tmp_path / "tone.wav"
    _make_wav(wav)
    try:
        with av.open(str(wav), mode="r", metadata_errors="ignore"):
            pass  # fine on PyAV versions that accept the kwarg
    except TypeError as e:
        assert "metadata_errors" in str(e)
        # and the shim path must still work:
        audio = transcription._decode_to_waveform(wav)
        assert len(audio) > 0
