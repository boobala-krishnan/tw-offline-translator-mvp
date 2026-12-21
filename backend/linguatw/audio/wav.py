"""WAV validation and decoding using only the Python standard library.

The browser recorder emits 16 kHz mono 16-bit PCM WAV, which Whisper consumes
directly. Accepting only PCM WAV keeps the request path free of ffmpeg or
other native decoders and makes format validation deterministic.
"""

from __future__ import annotations

import io
import sys
import wave
from array import array
from dataclasses import dataclass

from ..errors import AppError

MIN_SAMPLE_RATE = 8000
MAX_SAMPLE_RATE = 96000
SUPPORTED_CHANNELS = (1, 2)
WAV_SAMPLE_WIDTH = 2  # 16-bit PCM


@dataclass(frozen=True)
class DecodedAudio:
    """Mono float samples in [-1.0, 1.0] at ``sample_rate``."""

    samples: list[float]
    sample_rate: int
    duration_seconds: float
    source_sample_rate: int
    channels: int


def looks_like_wav(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] in (b"RIFF", b"RIFX") and data[8:12] == b"WAVE"


def _resample_linear(samples: list[float], source_rate: int, target_rate: int) -> list[float]:
    if source_rate == target_rate or not samples:
        return samples
    out_length = max(1, round(len(samples) * target_rate / source_rate))
    step = source_rate / target_rate
    last_index = len(samples) - 1
    out: list[float] = []
    for i in range(out_length):
        position = i * step
        index = int(position)
        if index >= last_index:
            out.append(samples[last_index])
            continue
        fraction = position - index
        out.append(samples[index] * (1.0 - fraction) + samples[index + 1] * fraction)
    return out


def decode_wav(
    data: bytes,
    *,
    target_sample_rate: int = 16000,
    min_duration_s: float = 0.25,
    max_duration_s: float = 30.0,
) -> DecodedAudio:
    """Validate and decode 16-bit PCM WAV bytes into mono float samples.

    Raises :class:`AppError` with stable error codes for every invalid case.
    """
    if not data:
        raise AppError("invalid_audio", "The audio upload was empty.", 400)
    if not looks_like_wav(data):
        raise AppError("invalid_audio", "The upload is not a RIFF/WAVE audio file.", 400)

    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            channels = reader.getnchannels()
            sample_width = reader.getsampwidth()
            source_rate = reader.getframerate()
            frame_count = reader.getnframes()
            compression = reader.getcomptype()
            frames = reader.readframes(frame_count)
    except (wave.Error, EOFError, ValueError) as exc:
        raise AppError("invalid_audio", "The WAV file could not be decoded.", 400) from exc

    if compression != "NONE":
        raise AppError("invalid_audio", "Only uncompressed PCM WAV audio is supported.", 400)
    if channels not in SUPPORTED_CHANNELS:
        raise AppError("invalid_audio", "Only mono or stereo WAV audio is supported.", 400)
    if sample_width != WAV_SAMPLE_WIDTH:
        raise AppError("invalid_audio", "Only 16-bit PCM WAV audio is supported.", 400)
    if not (MIN_SAMPLE_RATE <= source_rate <= MAX_SAMPLE_RATE):
        raise AppError(
            "invalid_audio",
            f"WAV sample rate must be between {MIN_SAMPLE_RATE} and {MAX_SAMPLE_RATE} Hz.",
            400,
        )
    if frame_count <= 0 or not frames:
        raise AppError("invalid_audio", "The audio file contains no samples.", 400)

    duration = frame_count / source_rate
    if duration < min_duration_s:
        raise AppError(
            "audio_too_short",
            "The recording is too short. Try again and speak a full phrase.",
            400,
            retryable=True,
        )
    if duration > max_duration_s:
        raise AppError(
            "audio_too_long",
            f"The recording is longer than the {max_duration_s:g}-second limit. Record a shorter phrase.",
            400,
            retryable=True,
        )

    pcm = array("h")
    pcm.frombytes(frames[: frame_count * channels * WAV_SAMPLE_WIDTH])
    if sys.byteorder == "big":
        pcm.byteswap()

    scale = 1.0 / 32768.0
    if channels == 2:
        count = len(pcm) // 2
        mono = [(pcm[2 * i] + pcm[2 * i + 1]) * 0.5 * scale for i in range(count)]
    else:
        mono = [value * scale for value in pcm]

    samples = _resample_linear(mono, source_rate, target_sample_rate)
    return DecodedAudio(
        samples=samples,
        sample_rate=target_sample_rate,
        duration_seconds=duration,
        source_sample_rate=source_rate,
        channels=channels,
    )
