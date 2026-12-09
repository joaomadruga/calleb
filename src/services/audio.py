import io
import wave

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


def wav8(payload: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(payload)
    return buffer.getvalue()


class SpeechSegmenter:
    def __init__(self):
        self.frames = bytearray()
        self.silence_ms = 0
        self.speech_ms = 0

    def add(self, pcm: bytes) -> bytes | None:
        if not pcm:
            return None
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        duration_ms = len(samples) / 8
        rms = float(np.sqrt(np.mean(samples * samples)))
        active = rms > 500
        if active:
            self.speech_ms += duration_ms
            self.silence_ms = 0
        elif self.speech_ms:
            self.silence_ms += duration_ms
        if self.speech_ms or active:
            self.frames.extend(pcm)
        if (self.speech_ms >= 300 and self.silence_ms >= 800) or len(self.frames) >= 8 * 16000:
            segment = bytes(self.frames)
            self.frames.clear()
            self.speech_ms = 0
            self.silence_ms = 0
            return segment
        return None
