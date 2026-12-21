"""Direct tests for WAV validation/decoding (no HTTP, no models)."""

from __future__ import annotations

import io
import math
import struct
import wave

import pytest
from conftest import make_wav

from linguatw.audio.wav import decode_wav, looks_like_wav
from linguatw.errors import AppError


def test_looks_like_wav() -> None:
    assert looks_like_wav(make_wav(0.3))
    assert not looks_like_wav(b"")
    assert not looks_like_wav(b"RIFF\x00\x00\x00\x00AVI ")
    assert not looks_like_wav(b"not audio at all")


def test_decode_mono_16k() -> None:
    data = make_wav(1.0, rate=16000, channels=1, amplitude=0.5)
    decoded = decode_wav(data)
    assert decoded.sample_rate == 16000
    assert decoded.source_sample_rate == 16000
    assert decoded.channels == 1
    assert decoded.duration_seconds == pytest.approx(1.0, abs=0.001)
    assert len(decoded.samples) == 16000
    assert all(-1.0 <= value <= 1.0 for value in decoded.samples)
    assert max(abs(value) for value in decoded.samples) == pytest.approx(0.5, abs=0.01)


def test_decode_stereo_44k_resamples_to_16k() -> None:
    data = make_wav(0.5, rate=44100, channels=2, amplitude=0.3)
    decoded = decode_wav(data)
    assert decoded.source_sample_rate == 44100
    assert decoded.channels == 2
    assert decoded.sample_rate == 16000
    assert decoded.duration_seconds == pytest.approx(0.5, abs=0.001)
    assert len(decoded.samples) == pytest.approx(8000, abs=2)
    assert all(-1.0 <= value <= 1.0 for value in decoded.samples)


def test_decode_stereo_downmix_averages_channels() -> None:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(2)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        frames = struct.pack("<hh", 1000, 3000) * 10 + struct.pack("<hh", 2000, 2000) * 8000
        writer.writeframes(frames)
    decoded = decode_wav(buffer.getvalue())
    assert len(decoded.samples) == 8010
    assert decoded.samples[0] == pytest.approx(2000 / 32768)
    assert decoded.samples[-1] == pytest.approx(2000 / 32768)


def test_decode_short_signal_returns_float_range() -> None:
    data = make_wav(0.3, rate=16000, channels=1, amplitude=1.0)
    decoded = decode_wav(data)
    expected = [math.sin(2 * math.pi * 440 * i / 16000) for i in range(4800)]
    assert decoded.samples[5] == pytest.approx(expected[5], abs=0.001)


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"", "invalid_audio"),
        (b"RIFF", "invalid_audio"),
        (b"RIFF\x24\x00\x00\x00WAVEfmt ", "invalid_audio"),
        (b"this is definitely not audio", "invalid_audio"),
    ],
)
def test_decode_rejects_malformed_bytes(data: bytes, code: str) -> None:
    with pytest.raises(AppError) as excinfo:
        decode_wav(data)
    assert excinfo.value.code == code
    assert excinfo.value.status_code == 400


def test_decode_rejects_zero_frames() -> None:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        writer.writeframes(b"")
    with pytest.raises(AppError) as excinfo:
        decode_wav(buffer.getvalue())
    assert excinfo.value.code == "invalid_audio"


def test_decode_rejects_non_pcm_encoding() -> None:
    data = bytearray(make_wav(0.5))
    # WAVE format tag lives at offset 20 in a canonical 44-byte PCM header.
    data[20:22] = struct.pack("<H", 3)  # IEEE float
    with pytest.raises(AppError) as excinfo:
        decode_wav(bytes(data))
    assert excinfo.value.code == "invalid_audio"


def test_decode_rejects_8_bit_pcm() -> None:
    with pytest.raises(AppError) as excinfo:
        decode_wav(make_wav(0.5, sample_width=1))
    assert excinfo.value.code == "invalid_audio"


def test_decode_rejects_three_channels() -> None:
    with pytest.raises(AppError) as excinfo:
        decode_wav(make_wav(0.5, channels=3))
    assert excinfo.value.code == "invalid_audio"


def test_decode_rejects_unsupported_sample_rate() -> None:
    with pytest.raises(AppError) as excinfo:
        decode_wav(make_wav(0.5, rate=4000))
    assert excinfo.value.code == "invalid_audio"


def test_decode_rejects_too_short_audio() -> None:
    with pytest.raises(AppError) as excinfo:
        decode_wav(make_wav(0.1), min_duration_s=0.25)
    assert excinfo.value.code == "audio_too_short"
    assert excinfo.value.retryable is True


def test_decode_rejects_too_long_audio() -> None:
    with pytest.raises(AppError) as excinfo:
        decode_wav(make_wav(1.0), max_duration_s=0.5)
    assert excinfo.value.code == "audio_too_long"
    assert excinfo.value.retryable is True
