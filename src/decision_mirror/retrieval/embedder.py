import hashlib
import importlib.metadata
import logging
import math
import os
import re
import threading
from abc import ABC, abstractmethod
from typing import Any, Callable

import numpy

logger = logging.getLogger(__name__)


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


# ---------------------------------------------------------------------------
# Real embedder (C3, Day 2)
# ---------------------------------------------------------------------------

# Chosen in the C3 Day 1 evaluation (docs/tasks/task-6-roles/retrieval_model_choice.md).
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EMBEDDING_MODEL_ENV_VAR = "DM_EMBEDDING_MODEL"
_KNOWN_DIMS = {DEFAULT_EMBEDDING_MODEL: 384}
_LIBRARY_NAME = "sentence-transformers"


class EmbedderUnavailableError(RuntimeError):
    """The embedding library or model files could not be used."""


def _default_model_factory(model_name: str, device: str | None) -> Any:
    from sentence_transformers import SentenceTransformer  # imported only when needed

    return SentenceTransformer(model_name, device=device)


# One loaded model per process, shared by every embedder instance: loading the
# weights twice would double the memory for no benefit.
_SHARED_MODELS: dict[tuple[str, str | None], Any] = {}
_SHARED_MODELS_LOCK = threading.Lock()


def _shared_model(name: str, device: str | None, factory) -> Any:
    key = (name, device)
    with _SHARED_MODELS_LOCK:
        model = _SHARED_MODELS.get(key)
        if model is None:
            model = factory(name, device)
            _SHARED_MODELS[key] = model
        return model


class SentenceTransformerEmbedder(Embedder):
    """Local sentence-transformers embedder.

    The model is loaded once, on first use, never on construction. Vectors are
    returned normalized to length 1, so cosine similarity is a dot product.
    The model name comes from the argument, then the DM_EMBEDDING_MODEL
    environment variable, then the Day 1 default.
    """

    def __init__(
        self,
        model_name: str | None = None,
        *,
        batch_size: int = 32,
        device: str | None = None,
        model_factory: Callable[[str, str | None], Any] | None = None,
    ) -> None:
        name = model_name or os.environ.get(EMBEDDING_MODEL_ENV_VAR) or DEFAULT_EMBEDDING_MODEL
        if not name.strip():
            raise ValueError("model_name must not be empty")
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")
        self._model_name = name.strip()
        self._batch_size = batch_size
        self._device = device
        self._model_factory = model_factory or _default_model_factory
        self._model: Any = None
        self._loaded_dim: int | None = None
        self._lock = threading.Lock()

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def model_version(self) -> str:
        try:
            library_version = importlib.metadata.version(_LIBRARY_NAME)
        except importlib.metadata.PackageNotFoundError as error:
            raise EmbedderUnavailableError(
                f"{_LIBRARY_NAME} is not installed; run: pip install {_LIBRARY_NAME}"
            ) from error
        return f"{self._model_name}+{_LIBRARY_NAME}-{library_version}"

    @property
    def dim(self) -> int:
        known = _KNOWN_DIMS.get(self._model_name)
        if known is not None:
            return known
        self._ensure_loaded()
        assert self._loaded_dim is not None
        return self._loaded_dim

    def _ensure_loaded(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                # Shared per process: a second embedder instance reuses the
                # weights this one loaded instead of loading its own copy. A
                # caller that brought its own factory gets its own model, so
                # nothing leaks between tests or between two model choices.
                model = (
                    _shared_model(self._model_name, self._device, self._model_factory)
                    if self._model_factory is _default_model_factory
                    else self._model_factory(self._model_name, self._device)
                )
            except ImportError as error:
                raise EmbedderUnavailableError(
                    f"{_LIBRARY_NAME} is not installed; run: pip install {_LIBRARY_NAME}"
                ) from error
            except Exception as error:
                raise EmbedderUnavailableError(
                    f"could not load embedding model {self._model_name!r}: "
                    f"{type(error).__name__}: {error}"
                ) from error

            get_dim = getattr(model, "get_embedding_dimension", None) or getattr(
                model, "get_sentence_embedding_dimension"
            )
            actual_dim = int(get_dim())
            expected = _KNOWN_DIMS.get(self._model_name)
            if expected is not None and actual_dim != expected:
                raise EmbedderUnavailableError(
                    f"model {self._model_name!r} produces {actual_dim}-dimensional "
                    f"vectors, expected {expected}"
                )
            self._model = model
            self._loaded_dim = actual_dim
            return model

    def embed(self, texts: list[str]) -> list[list[float]]:
        if isinstance(texts, str) or not isinstance(texts, (list, tuple)):
            raise TypeError("texts must be a list of strings")
        if not texts:
            return []
        for index, text in enumerate(texts):
            if not isinstance(text, str):
                raise TypeError(f"texts[{index}] must be a string")
            if not text.strip():
                raise ValueError(f"texts[{index}] is empty")

        model = self._ensure_loaded()
        raw = model.encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        matrix = numpy.asarray(raw, dtype=numpy.float64)
        if matrix.ndim != 2 or matrix.shape[0] != len(texts):
            raise ValueError(f"unexpected embedding shape {matrix.shape}")
        if matrix.shape[1] != self._loaded_dim:
            raise ValueError(
                f"expected {self._loaded_dim}-dimensional vectors, got {matrix.shape[1]}"
            )
        if not numpy.isfinite(matrix).all():
            raise ValueError("model returned non-finite values")
        norms = numpy.linalg.norm(matrix, axis=1, keepdims=True)
        if (norms == 0).any():
            raise ValueError("model returned a zero vector")
        return (matrix / norms).tolist()
