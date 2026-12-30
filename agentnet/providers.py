"""Batched neural embeddings through the same loopback transport as tokenization."""
import http.client
import math

_DEFAULT_BATCH_SIZE = 8


def validate_embedding_config(cfg: dict) -> None:
    if cfg.get("provider", "llamacpp") not in ("llamacpp", "ollama"):
        raise ValueError("Embedding provider must be llamacpp or ollama")
    port = cfg.get("embedding_port")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Set embedding_port to a local port from 1 to 65535")
    if not isinstance(cfg.get("model"), str) or not cfg["model"].strip():
        raise ValueError("Set model to a stable embedding model revision")
    for key in ("query_prefix", "document_prefix"):
        if not isinstance(cfg.get(key, ""), str):
            raise ValueError(f"{key} must be a string")
    size = cfg.get("embedding_batch_size", _DEFAULT_BATCH_SIZE)
    if type(size) is not int or not 1 <= size <= 32:
        raise ValueError("embedding_batch_size must be an integer from 1 to 32")


def _request(inputs, cfg):
    from .features import local_post

    ollama = cfg.get("provider", "llamacpp") == "ollama"
    path = "/api/embed" if ollama else "/v1/embeddings"
    payload = {"model": cfg["model"], "input": inputs}
    if ollama:
        payload["truncate"] = False
    try:
        reply = local_post(cfg["embedding_port"], path, payload)
    except (OSError, http.client.HTTPException, ValueError, RecursionError) as exc:
        raise ValueError(f"Local embedding request failed at {path}") from exc
    if not isinstance(reply, dict) or "error" in reply:
        raise ValueError("Invalid local embedding response")
    rows = reply.get("embeddings" if ollama else "data")
    if not isinstance(rows, list) or len(rows) != len(inputs):
        raise ValueError("Expected one embedding per input")
    if ollama:
        return rows

    # OpenAI-compatible responses can arrive out of order. Never guess the
    # association between an indexed source and a returned vector.
    ordered = {}
    for row in rows:
        index = row.get("index") if isinstance(row, dict) else None
        if type(index) is not int or not 0 <= index < len(inputs) or index in ordered:
            raise ValueError("Invalid or duplicate embedding index")
        ordered[index] = row.get("embedding")
    return [ordered[i] for i in range(len(inputs))]


def _vector(row):
    if not isinstance(row, list) or not 1 <= len(row) <= 32768:
        raise ValueError("Invalid embedding shape")
    if any(type(x) not in (float, int) for x in row):
        raise ValueError("Expected numeric embedding components")
    try:
        vector = list(map(float, row))
    except OverflowError as exc:
        raise ValueError("Embedding component out of range") from exc
    # The symmetric int8 quantizer needs a finite, nonzero scale.
    if not all(map(math.isfinite, vector)) or max(map(abs, vector)) / 127 == 0:
        raise ValueError("Expected a finite, nonzero embedding")
    return vector


def embed_batch(texts: list[str], cfg: dict, *, query: bool = False) -> list[list[float]]:
    """Embed texts in input order. Any failed batch invalidates the entire call."""
    validate_embedding_config(cfg)
    if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
        raise ValueError("Embedding input must be a list of strings")
    prefix = cfg.get("query_prefix" if query else "document_prefix", "")
    size = cfg.get("embedding_batch_size", _DEFAULT_BATCH_SIZE)
    vectors = []
    for start in range(0, len(texts), size):
        inputs = [prefix + text for text in texts[start:start + size]]
        for row in _request(inputs, cfg):
            vector = _vector(row)
            if vectors and len(vector) != len(vectors[0]):
                raise ValueError("Embedding dimension changed between inputs")
            vectors.append(vector)
    return vectors
