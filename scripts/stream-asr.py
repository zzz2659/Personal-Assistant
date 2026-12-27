"""Single utterance per process. 200ms PCM16 windows in, partial text lines out."""
from pathlib import Path
import sys
import os
import json
import numpy as np
import sherpa_onnx

os.chdir(
    Path(__file__).resolve().parents[1]
    / "runtime"
    / "sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05"
)
recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
    tokens="tokens.txt",
    encoder="encoder.int8.onnx",
    decoder="decoder.onnx",
    joiner="joiner.int8.onnx",
    num_threads=2,
)
stream = recognizer.create_stream()
while True:
    raw = sys.stdin.buffer.read(6400)
    if not raw:
        break
    stream.accept_waveform(16000, np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768)
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)
    print(json.dumps(recognizer.get_result(stream).strip()), flush=True)
