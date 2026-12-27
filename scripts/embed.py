"""Local BGE CLS vectors. Read a JSON array over stdin and return one cosine per note."""
import json
import os
from pathlib import Path
import re
import sys
import unicodedata
import numpy as np
import onnxruntime as ort

os.chdir(Path(__file__).resolve().parents[1] / "runtime" / "bge")
vocab = {
    word: i for i, word in enumerate(Path("vocab.txt").read_text(encoding="utf-8").splitlines())
}


def encode(text):
    ids = [vocab["[CLS]"]]
    for part in re.findall(r"[a-z0-9]+|[^\s]", unicodedata.normalize("NFKC", text).lower()):
        prefix = ""
        pieces = []
        while part:
            for end in range(min(len(part), 100), 0, -1):
                key = prefix + part[:end]
                if key in vocab:
                    pieces.append(vocab[key])
                    part = part[end:]
                    prefix = "##"
                    break
            else:
                pieces = [vocab["[UNK]"]]
                break
        ids.extend(pieces)
    return [ids[:1] + ids[i : i + 250] + [vocab["[SEP]"]] for i in range(1, max(2, len(ids)), 250)]


options = ort.SessionOptions()
options.intra_op_num_threads = 2
session = ort.InferenceSession(
    "model.onnx", sess_options=options, providers=["CPUExecutionProvider"]
)
texts = json.loads(sys.stdin.buffer.read())
texts[0] = "为这个句子生成表示以用于检索相关文章：" + texts[0]
pairs = sorted([(i, s) for i, t in enumerate(texts) for s in encode(t)], key=lambda x: len(x[1]))
vectors = [[] for t in texts]
for i in range(0, len(pairs), 8):
    batch = pairs[i : i + 8]
    tokens = np.zeros((len(batch), len(batch[-1][1])), dtype=np.int64)
    for j, (_, ids) in enumerate(batch):
        tokens[j, : len(ids)] = ids
    inputs = dict(
        input_ids=tokens,
        token_type_ids=np.zeros_like(tokens),
        attention_mask=(tokens != 0).astype(np.int64),
    )
    raw = session.run(None, {x.name: inputs[x.name] for x in session.get_inputs()})[0]
    if raw.ndim == 3:
        raw = raw[:, 0, :]
    for (k, _), v in zip(batch, raw):
        vectors[k].append(v / max(np.linalg.norm(v), 1e-9))
print(
    json.dumps(
        [float(np.max(np.array(group) @ vectors[0][0])) for group in vectors[1:]], allow_nan=False
    )
)
