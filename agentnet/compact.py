"""A small contrastive text encoder. Training uses NumPy, serving uses Python only."""
from collections import Counter
from functools import lru_cache
import json
import math
from pathlib import Path

from .features import digest, terms

DIM = 32
FORMAT = "agentnet-bow-tanh-v1"
DEFAULT = Path(__file__).with_name("compact.json")


def model_path(cfg):
    if "encoder_file" in cfg:
        return (Path(cfg["_base"]) / cfg["encoder_file"]).resolve()
    return DEFAULT


def model_bytes(path):
    with path.open("rb") as stream:
        raw = stream.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError("Compact encoder exceeds 8 MB")
    return raw


@lru_cache(maxsize=4)
def _load(path, expected):
    raw = model_bytes(path)
    if digest(raw) != expected:
        raise ValueError("Encoder changed during use. Sync again.")
    data = json.loads(raw)
    if data.get("format") != FORMAT:
        raise ValueError("Unknown compact encoder format")
    weights = data["weights"]
    if not isinstance(weights, dict) or not weights or any(
        not isinstance(row, list) or len(row) != DIM or
        any(type(v) is not int or abs(v) > 127 for v in row)
        for row in weights.values()
    ):
        raise ValueError("Invalid compact weights")
    scale = data["scale"]
    if not isinstance(scale, (float, int)) or not 0 < scale < 1e4:
        raise ValueError("Invalid compact weight scale")
    return weights, scale


def encode(text, cfg):
    weights, scale = _load(model_path(cfg), cfg["_encoder_sha"])
    known = {t for t in terms(text) if t in weights}
    if not known:
        return [0.0] * DIM
    factor = scale / math.sqrt(len(known))
    return [math.tanh(sum(weights[t][d] for t in known) * factor) for d in range(DIM)]


def train(groups, seed=17, steps=200):
    """Supervised contrastive training with a shared projection for both roles."""
    import numpy as np

    if not isinstance(groups, list) or not 2 <= len(groups) <= 256:
        raise ValueError("Supply 2 to 256 groups of related phrases")
    phrases, labels = [], []
    for label, group in enumerate(groups):
        if not isinstance(group, list) or not 2 <= len(group) <= 16:
            raise ValueError("Each group needs 2 to 16 related phrases")
        for phrase in group:
            if not isinstance(phrase, str) or len(phrase) > 500 or not terms(phrase):
                raise ValueError("Each phrase needs 1 to 500 characters and at least one term")
            phrases.append(set(terms(phrase)))
            labels.append(label)
    counts = Counter(t for phrase in phrases for t in phrase)
    words = sorted(t for t in counts if counts[t] <= len(phrases) * 0.4)
    if len(phrases) > 1024 or not 1 <= len(words) <= 8192:
        raise ValueError("Use at most 1024 phrases and 8192 distinct informative terms")
    vocab = {word: i for i, word in enumerate(words)}
    x = np.zeros((len(phrases), len(words)))
    for i, phrase in enumerate(phrases):
        x[i, [vocab[w] for w in phrase if w in vocab]] = 1.0
    lengths = np.linalg.norm(x, axis=1, keepdims=True)
    if np.any(lengths == 0):
        raise ValueError("Each phrase needs at least one distinctive term")
    x /= lengths
    labels = np.asarray(labels)
    positives = (labels[:, None] == labels[None, :]).astype(float)
    np.fill_diagonal(positives, 0.0)
    positives /= positives.sum(axis=1, keepdims=True)
    rng = np.random.default_rng(seed)
    w = rng.normal(0.0, 0.09, (len(words), DIM))
    temperature = 0.12
    for _ in range(steps):
        # Drop individual input terms, retaining at least one per training row.
        batch = x * (rng.random(x.shape) > 0.25)
        empty = batch.sum(axis=1) == 0
        batch[empty] = x[empty]
        hidden = np.tanh(batch @ w)
        length = np.maximum(np.linalg.norm(hidden, axis=1, keepdims=True), 1e-8)
        z = hidden / length
        logits = (z @ z.T) / temperature
        np.fill_diagonal(logits, -np.inf)
        prob = np.exp(logits - logits.max(axis=1, keepdims=True))
        prob /= prob.sum(axis=1, keepdims=True)
        diff = (prob - positives) / (len(phrases) * temperature)
        grad = (diff + diff.T) @ z
        grad = (grad - z * (grad*z).sum(axis=1, keepdims=True)) / length
        w -= 0.5 * batch.T @ (grad * (1 - hidden**2))
    scale = float(abs(w).max() / 127)
    quantized = np.rint(w / scale).astype(int).tolist()
    return {"format": FORMAT, "scale": scale, "weights": dict(zip(words, quantized)),
            "training_digest": digest(groups), "steps": steps, "seed": seed}
