"""One answer per process. PCM comes through stdin, never a file."""
import sys
import os
from pathlib import Path

import numpy as np
import sherpa_onnx

root = (
    Path(__file__).resolve().parents[1]
    / "runtime"
    / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
)
os.chdir(root)
pcm = np.frombuffer(sys.stdin.buffer.read(), dtype="<i2").astype(np.float32) / 32768
if not pcm.size or np.max(np.abs(pcm)) < 0.004:
    sys.exit(0)
recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
    model="model.int8.onnx", tokens="tokens.txt", num_threads=3, language="", use_itn=True
)
rate = 16000
parts = []
while pcm.size:
    end = pcm.size
    if end > 26 * rate:
        # Prefer a pause between words to a hard cut through a syllable.
        windows = pcm[17 * rate : 24 * rate].reshape(-1, 800)
        end = 17 * rate + int(np.argmin(np.mean(windows**2, axis=1))) * 800 + 400
    samples, pcm = pcm[:end], pcm[end:]
    if np.max(np.abs(samples)) < 0.004:
        continue
    stream = recognizer.create_stream()
    stream.accept_waveform(rate, samples)
    recognizer.decode_stream(stream)
    parts.append(stream.result.text.strip())
sys.stdout.buffer.write(" ".join(parts).strip().encode("utf-8"))
