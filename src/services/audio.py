import io
import wave
from math import gcd

import numpy as np
from scipy.signal import resample_poly


def mulaw_to_pcm(payload: bytes) -> bytes:
    u = np.frombuffer(payload, dtype=np.uint8).astype(np.int32)
    u = ~u & 0xFF
    magnitude = (((u & 0x0F) << 3) + 0x84) << ((u >> 4) & 0x07)
    sample = np.where(u & 0x80, 0x84 - magnitude, magnitude - 0x84)
    return np.clip(sample, -32768, 32767).astype("<i2").tobytes()


def pcm_to_mulaw(payload: bytes) -> bytes:
    samples = np.frombuffer(payload, dtype="<i2").astype(np.int32)
    sign = samples < 0
    magnitude = np.minimum(np.abs(samples) + 0x84, 32635)
    exponent = np.zeros_like(magnitude)
    for threshold in (0xFF, 0x1FF, 0x3FF, 0x7FF, 0xFFF, 0x1FFF, 0x3FFF):
        exponent += magnitude > threshold
    mantissa = (magnitude >> (exponent + 3)) & 0x0F
    encoded = ~(np.where(sign, 0x80, 0) | (exponent << 4) | mantissa) & 0xFF
    return encoded.astype(np.uint8).tobytes()


def pcm8_to_pcm24(payload: bytes) -> bytes:
    samples = np.frombuffer(payload, dtype="<i2")
    return resample_poly(samples, 3, 1).astype("<i2").tobytes()


def pcm24_to_pcm8(payload: bytes) -> bytes:
    samples = np.frombuffer(payload, dtype="<i2")
    return resample_poly(samples, 1, 3).astype("<i2").tobytes()


def resample_pcm(payload: bytes, source_rate: int, target_rate: int) -> bytes:
    if source_rate == target_rate or not payload:
        return payload
    divisor = gcd(source_rate, target_rate)
    samples = np.frombuffer(payload, dtype="<i2").astype(np.float32)
    resampled = resample_poly(samples, target_rate // divisor, source_rate // divisor)
    return np.clip(resampled, -32768, 32767).astype("<i2").tobytes()


def rms(payload: bytes) -> float:
    samples = np.frombuffer(payload, dtype="<i2").astype(np.float32)
    return float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0


def read_wav(payload: bytes) -> tuple[bytes, int]:
    """Return mono PCM16 and its sample rate from a WAV file."""
    with wave.open(io.BytesIO(payload), "rb") as wav:
        if wav.getsampwidth() != 2:
            raise ValueError("Only 16-bit WAV audio is supported")
        frames = wav.readframes(wav.getnframes())
        channels = wav.getnchannels()
        rate = wav.getframerate()
    if channels > 1:
        samples = np.frombuffer(frames, dtype="<i2").reshape(-1, channels).mean(axis=1)
        frames = samples.astype("<i2").tobytes()
    return frames, rate


def wav8(payload: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(payload)
    return buffer.getvalue()


class SpeechSegmenter:
    """Energy-based segmentation of 8 kHz PCM16 into utterances."""

    def __init__(self, end_silence_ms: int = 800, min_speech_ms: int = 300, threshold: float = 500.0,
                 preroll_ms: int = 300):
        self.frames = bytearray()
        self.preroll: list[bytes] = []
        self.silence_ms = 0
        self.speech_ms = 0
        self.end_silence_ms = end_silence_ms
        self.min_speech_ms = min_speech_ms
        self.threshold = threshold
        self.preroll_ms = preroll_ms
        self.noise_floor = 0.0

    def reset(self) -> None:
        self.frames.clear()
        self.preroll.clear()
        self.speech_ms = 0
        self.silence_ms = 0

    def add(self, pcm: bytes) -> bytes | None:
        if not pcm:
            return None
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        duration_ms = len(samples) / 8
        level = float(np.sqrt(np.mean(samples * samples)))
        # Phone lines differ a lot in level: speech is anything well above the line's own noise.
        active = level > min(self.threshold, max(150.0, 3 * self.noise_floor))
        if not active and not self.speech_ms:
            self.noise_floor = level if not self.noise_floor else 0.98 * self.noise_floor + 0.02 * level
        if active:
            self.speech_ms += duration_ms
            self.silence_ms = 0
        elif self.speech_ms:
            self.silence_ms += duration_ms
        if self.speech_ms or active:
            if self.preroll:  # keep the soft start of the first word, which is below the threshold
                self.frames.extend(b"".join(self.preroll))
                self.preroll.clear()
            self.frames.extend(pcm)
        else:
            self.preroll.append(pcm)
            while len(self.preroll) > 1 and sum(len(f) for f in self.preroll) / 16 > self.preroll_ms:
                self.preroll.pop(0)
        if (self.speech_ms >= self.min_speech_ms and self.silence_ms >= self.end_silence_ms) or len(self.frames) >= 8 * 16000:
            segment = bytes(self.frames)
            self.reset()
            return segment
        return None
