"""Text features, offline token budgets and signed 8-bit vector storage."""
import hashlib
import http.client
import json
import math
import re
from array import array
from collections import Counter
from functools import lru_cache


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return hashlib.sha256((obj if isinstance(obj, bytes) else canonical(obj).encode())).hexdigest()


def terms(text):
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return re.findall(r"[^\W_]+", text.casefold())


COMMON = set("""a an and any are as at be been by can do does for from get has have how if in into is it its may
 must no not of on only or our out shall should so than that the their them then there these they this to until up
 use used using was we were what when where which who will with within without you your all each every after before
 more less least most new set value data test return true false none self name type rule rules policy page""".split())


def stem(word):
    for end in ("ies", "es", "s", "ing", "ed"):
        if word.endswith(end) and len(word)-len(end) >= 4:
            return word[:-len(end)]
    return word


def keywords(text):
    return {stem(w) for w in terms(text) if len(w) > 2 and not w.isdigit() and w not in COMMON}


def identifier(name):
    return "_" in name.strip("_") or bool(re.search(r"[a-z][A-Z]", name))


def written(name, text):
    """True when the text writes this name as code. A plain English word that equals a function name is not a reference."""
    return identifier(name) or text.strip() == name or bool(
        re.search(r"`" + re.escape(name) + r"(?:\(\))?`|(?<![\w$])" + re.escape(name) + r"\(\)", text))


# A deterministic byte-level tokenizer. Greedy longest piece with byte fallback.
# It measures AgentNet units, not billable tokens for an external provider.
_PIECES = """ the and for not from with this that will have when must only allow days
return policy changes business ticket pilot rules test flag member source status evidence
region code class import public private string true false null function check scope
def if else in of is on to a as by at or each for available provider review age
ing tion ed er ly al able ment ent ity re un de st th an in en on or ar it es
id text data case index service order get set time valid file error customer type
account limit active request change payment timeout retry default enabled result
end rule path def config option verify required name key version date match
allow apply start condition include context approved scope revision restrict same""".split()
_VOCAB = {x.encode() for p in _PIECES for x in (p, " " + p)}
_VOCAB.update([b"    ", b"\n\n", b'":', b',"', b'{"', b'"}', b'":"', b"()", b"->"])
_MAX = max(map(len, _VOCAB))


def tokenize(text):
    raw = text.encode()
    pos = 0
    while pos < len(raw):
        n = min(_MAX, len(raw) - pos)
        while n > 1 and raw[pos:pos+n] not in _VOCAB:
            n -= 1
        yield raw[pos:pos+n]
        pos += n


def local_post(port, path, data):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid local inference port")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request("POST", path, canonical(data).encode(), {"Content-Type": "application/json"})
        res = conn.getresponse()
        if res.status != 200:
            raise ValueError("Local model rejected request")
        payload = res.read(8_000_001)
        if len(payload) > 8_000_000:
            raise ValueError("Model response too large. Reduce embedding_batch_size.")
        return json.loads(payload)
    finally:
        conn.close()


def count(text, config):
    if config.get("tokenizer_port"):
        response = local_post(config["tokenizer_port"], "/tokenize",
                              {"content": text, "add_special": False})
        ids = response.get("tokens") if isinstance(response, dict) else None
        if not isinstance(ids, list) or (text and not ids) or any(type(i) is not int for i in ids):
            raise ValueError("Invalid token count from local model")
        return len(ids)
    return sum(1 for _ in tokenize(text))


@lru_cache(maxsize=8192)
def bucket(feature, dim):
    h = hashlib.blake2s(feature.encode(), digest_size=8).digest()
    return int.from_bytes(h[:4], "little") % dim, 1 if h[4] & 1 else -1


def encoder_config(cfg):
    # Preserve v0.1's loopback configuration while rejecting accidental routing.
    provider = cfg.setdefault("provider", "llamacpp" if "embedding_port" in cfg else "hash")
    if provider in ("hash", "compact"):
        if "embedding_port" in cfg:
            raise ValueError("Local in-process providers do not use embedding_port")
        if provider == "compact":
            from .compact import model_bytes, model_path, _load
            path = model_path(cfg)
            cfg["_encoder_sha"] = digest(model_bytes(path))
            _load(path, cfg["_encoder_sha"])
    else:
        from .providers import validate_embedding_config
        validate_embedding_config(cfg)
    if "encoder_file" in cfg and provider != "compact":
        raise ValueError("encoder_file requires provider compact")


def vectors(texts, config, *, query=False):
    if config.get("provider") == "compact":
        from .compact import encode
        return [encode(t, config) for t in texts]
    if config.get("embedding_port"):
        from .providers import embed_batch
        return embed_batch(texts, config, query=query)
    return [hashed(t) for t in texts]


def vector(text, config):
    return vectors([text], config, query=True)[0]


def hashed(text):
    dim = 768
    v = [0.] * dim
    words = terms(text)
    features = Counter(words)
    for w in words:
        if len(w) >= 4:
            for i in range(len(w)-2):
                features["~"+w[i:i+3]] += 1
    for f, n in features.items():
        i, sign = bucket(f, dim)
        v[i] += sign * (1 + math.log(n)) * (0.25 if f.startswith("~") else 1)
    return v


def quantize(v):
    """Symmetric int8. Keep scale for reconstruction. Cosine cancels it."""
    scale = (max(map(abs, v)) or 1) / 127
    q = array("b", [max(-127, min(127, round(x / scale))) for x in v])
    return q.tobytes(), scale, math.sqrt(sum(x*x for x in q)) or 1.


def nearest(db, text, config, k=30):
    q, _, norm = quantize(vector(text, config))
    sparse = [(i, x) for i, x in enumerate(memoryview(q).cast("b")) if x]
    if not sparse:
        return []
    threshold = 0.45 if config.get("provider") == "compact" else 0.05
    scores = []
    for key, blob, length in db.execute("SELECT id,vec,norm FROM node"):
        if len(q) != len(blob):
            raise ValueError("Embedding dimension changed. Update model identifier and sync.")
        v = memoryview(blob).cast("b")
        sim = sum(x * v[i] for i, x in sparse) / (norm * length)
        if sim > threshold:
            scores.append((key, sim))
    return [key for key, score in sorted(scores, key=lambda p: (-p[1], p[0]))[:k]]
