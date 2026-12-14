"""音频小工具：WAV 读写、音量估计、Claude Code 提醒的“叮咚”。这个版本不朗读。"""

from __future__ import annotations

import io
import struct
import wave

import numpy as np


class AudioError(Exception):
    pass


def chime(rate: int) -> bytes:
    """“叮咚”两声（E6 → C6），带淡入淡出，s16le。"""
    parts = []
    for freq, dur in ((1318.5, 0.16), (1046.5, 0.26)):
        t = np.arange(int(rate * dur)) / rate
        env = np.minimum(1.0, t / 0.01) * np.exp(-t * 6.0)
        parts.append(np.sin(2 * np.pi * freq * t) * env * 0.45 * 32767)
        parts.append(np.zeros(int(rate * 0.03)))
    parts.append(np.zeros(int(rate * 0.12)))
    return np.concatenate(parts).astype("<i2").tobytes()


def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    """返回 (int16 单声道样本, 采样率)。立体声取左声道。"""
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            if w.getsampwidth() != 2:
                raise AudioError("只支持 16 位 PCM WAV")
            rate = w.getframerate()
            channels = w.getnchannels()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as exc:
        raise AudioError(f"无效的 WAV：{exc}") from exc
    samples = np.frombuffer(frames, dtype="<i2")
    if channels > 1:
        samples = samples[::channels]
    return samples.copy(), rate


def build_wav(samples: np.ndarray, rate: int) -> bytes:
    pcm = np.asarray(samples, dtype="<i2").tobytes()
    header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    header += b"data" + struct.pack("<I", len(pcm))
    return header + pcm


def rms_dbfs(samples: np.ndarray) -> float:
    if len(samples) == 0:
        return -120.0
    x = np.asarray(samples, dtype=np.float64) / 32768.0
    rms = float(np.sqrt(np.mean(x * x)))
    return 20 * np.log10(max(rms, 1e-6))


def duration_s(samples: np.ndarray, rate: int) -> float:
    return len(samples) / float(rate) if rate else 0.0
