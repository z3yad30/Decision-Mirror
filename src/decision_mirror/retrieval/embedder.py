import hashlib
import math
import re
from abc import ABC, abstractmethod


class Embedder(ABC):
    @property
    @abstractmethod
    def model_version(self) -> str:
        pass

    @property
    @abstractmethod
    def dim(self) -> int:
        pass

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        pass


class FakeEmbedder(Embedder):
    def __init__(self, dim: int = 64) -> None:
        if dim <= 0:
            raise ValueError("dim must be greater than zero")
        self._dim = dim

    @property
    def model_version(self) -> str:
        return "fake-v1"

    @property
    def dim(self) -> int:
        return self._dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * self.dim
            for word in re.findall(r"\b\w+\b", text.lower()):
                bucket = int.from_bytes(
                    hashlib.sha256(word.encode("utf-8")).digest(),
                    byteorder="big",
                ) % self.dim
                vector[bucket] += 1.0
            norm = math.sqrt(sum(value * value for value in vector))
            if norm:
                vector = [value / norm for value in vector]
            vectors.append(vector)
        return vectors


def build_embedding_text(decision_text: str, context_paragraph: str | None) -> str:
    """Build the single shared text used for stored vectors and search vectors."""
    decision = decision_text.strip()
    context = context_paragraph.strip() if context_paragraph is not None else ""
    if not context:
        return decision
    return decision + "\n\n" + context
