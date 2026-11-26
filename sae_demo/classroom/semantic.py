import os
import re
from functools import cache
from hashlib import file_digest
from pathlib import Path
from tempfile import NamedTemporaryFile, gettempdir
from threading import Lock
from urllib.request import urlopen

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

MODEL_NAME = "all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODEL_URL = f"https://huggingface.co/sentence-transformers/{MODEL_NAME}/resolve/{REVISION}/"
ASSETS = {
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    "onnx/model_quint8_avx2.onnx": "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21",
}
NEGATION = re.compile(r"\b(?:not|never|no|without|cannot)\b|n['’]t\b", re.IGNORECASE)
model_lock = Lock()


def _matches(path: Path, digest: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest() == digest


def _asset(directory: Path, name: str) -> Path:
    target = directory / Path(name).name
    if _matches(target, ASSETS[name]):
        return target
    directory.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=directory, delete=False) as download:
            temporary = Path(download.name)
            with urlopen(MODEL_URL + name, timeout=30) as source:
                while block := source.read(1024 * 1024):
                    download.write(block)
        # Close the handle before verifying and renaming, including on Windows.
        if not _matches(temporary, ASSETS[name]):
            raise ValueError(f"Checksum mismatch for {Path(name).name}")
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target


@cache
def _load() -> tuple[Tokenizer, ort.InferenceSession]:
    directory = Path(os.getenv("SAE_MODEL_DIR", str(Path(gettempdir()) / f"sae-minilm-{REVISION[:8]}")))
    tokenizer_path, graph_path = [_asset(directory, name) for name in ASSETS]
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    graph = ort.InferenceSession(str(graph_path), sess_options=options, providers=["CPUExecutionProvider"])
    return tokenizer, graph


def _embed(texts: list[str]) -> tuple[np.ndarray, list[bool]]:
    with model_lock:
        tokenizer, graph = _load()
    encodings = tokenizer.encode_batch(texts)
    input_ids = np.asarray([item.ids for item in encodings], dtype=np.int64)
    mask = np.asarray([item.attention_mask for item in encodings], dtype=np.int64)
    token_types = np.asarray([item.type_ids for item in encodings], dtype=np.int64)
    inputs = {"input_ids": input_ids, "attention_mask": mask, "token_type_ids": token_types}
    token_vectors = graph.run(None, {item.name: inputs[item.name] for item in graph.get_inputs()})[0]
    pooled = (token_vectors * mask[..., None]).sum(axis=1) / mask.sum(axis=1, keepdims=True).clip(min=1)
    vectors = pooled / np.linalg.norm(pooled, axis=1, keepdims=True).clip(min=1e-12)
    return vectors, [bool(item.overflowing) for item in encodings]


def suggest_grades(questions: list[dict], answers: dict[str, str]) -> dict[str, dict]:
    results = {}
    compared = []
    for index, question in enumerate(questions):
        answer = answers.get(str(index), "")
        if answer.strip():
            compared.append((str(index), question, answer))
        else:
            results[str(index)] = {"score": 0, "similarity": None, "note": "No answer submitted"}

    if not compared:
        return results
    texts = [text for _, question, answer in compared for text in (question["reference"], answer)]
    vectors, truncated = _embed(texts)
    for index, (key, question, answer) in enumerate(compared):
        offset = 2 * index
        similarity = float(vectors[offset] @ vectors[offset + 1])
        fraction = min(1.0, max(0.0, (similarity - 0.35) / 0.52))
        score = round(question["marks"] * fraction)
        note = "Review against the marking guide"
        if truncated[offset] or truncated[offset + 1]:
            note = "Long text was truncated by the model"
            score = None
        elif bool(NEGATION.search(question["reference"])) != bool(NEGATION.search(answer)):
            note = "Check whether negation changes the meaning"
            score = None
        elif similarity < 0.70:
            note = "Check for missing or different concepts"
        results[key] = {
            "score": score,
            "similarity": round(similarity, 3),
            "note": note,
        }
    return results
