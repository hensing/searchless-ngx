"""Deterministic, offline embedding function for tests.

Hashed bag-of-words (plus character trigrams) projected into a fixed dimension and
L2-normalised. It has no semantic knowledge, but lexical overlap gives a stable
ranking, which is all the unit tests and the synthetic eval need. No network, no
model download.
"""
import hashlib
import math
import re

from chromadb.api.types import Documents, EmbeddingFunction, Embeddings

DIM = 256
_TOKEN = re.compile(r"\w+", re.UNICODE)


def _features(text: str) -> list[str]:
    words = [w.lower() for w in _TOKEN.findall(text)]
    feats = list(words)
    for w in words:
        padded = f"#{w}#"
        feats.extend(padded[i : i + 3] for i in range(len(padded) - 2))
    return feats


def hash_embed(text: str) -> list[float]:
    vec = [0.0] * DIM
    for f in _features(text):
        h = int.from_bytes(hashlib.md5(f.encode()).digest()[:4], "little")
        vec[h % DIM] += 1.0 if (h >> 31) & 1 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class HashingEmbeddingFunction(EmbeddingFunction):
    def __init__(self):
        pass

    def __call__(self, input: Documents) -> Embeddings:
        return [hash_embed(t) for t in input]

    def embed_documents(self, texts):
        return [hash_embed(t) for t in texts]

    def embed_query(self, text):
        return hash_embed(text)

    @staticmethod
    def name() -> str:
        return "test-hashing"

    def get_config(self):
        return {}

    @staticmethod
    def build_from_config(config):
        return HashingEmbeddingFunction()
