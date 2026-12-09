"""Tests for SentenceTransformerEmbedder.

All tests except the last one use a fake model object. They check the adapter
(loading, shape, normalization, errors), not the quality of the real model; the
real quality evaluation is the Day 1 comparison. The last test uses the real
model and is skipped when the model files are not on this machine.
"""
import importlib.metadata

import numpy
import pytest

from decision_mirror.retrieval import embedder as embedder_module
from decision_mirror.retrieval.embedder import (
    DEFAULT_EMBEDDING_MODEL,
    EMBEDDING_MODEL_ENV_VAR,
    EmbedderUnavailableError,
    SentenceTransformerEmbedder,
)


class FakeModel:
    """Returns deterministic, deliberately NOT normalized vectors."""

    def __init__(self, dim=384):
        self.dim = dim
        self.encode_calls = []

    def get_embedding_dimension(self):
        return self.dim

    def encode(self, texts, **kwargs):
        self.encode_calls.append((list(texts), kwargs))
        rows = []
        for text in texts:
            generator = numpy.random.default_rng(abs(hash(text)) % (2**32))
            rows.append(generator.normal(size=self.dim) * 5.0)
        return numpy.asarray(rows, dtype=numpy.float32)


class CountingFactory:
    def __init__(self, dim=384):
        self.calls = 0
        self.dim = dim
        self.model = FakeModel(dim)

    def __call__(self, name, device):
        self.calls += 1
        self.last_args = (name, device)
        return self.model


@pytest.fixture(autouse=True)
def installed_library(monkeypatch):
    real_version = importlib.metadata.version

    def fake_version(name):
        return "9.9.9" if name == "sentence-transformers" else real_version(name)

    monkeypatch.setattr(importlib.metadata, "version", fake_version)
    monkeypatch.delenv(EMBEDDING_MODEL_ENV_VAR, raising=False)


def make(factory=None, **kwargs):
    return SentenceTransformerEmbedder(model_factory=factory or CountingFactory(), **kwargs)


def test_default_model_is_the_day1_selection():
    assert DEFAULT_EMBEDDING_MODEL == (
        "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    )
    assert make().model_name == DEFAULT_EMBEDDING_MODEL


def test_model_name_is_configurable_by_argument_and_environment(monkeypatch):
    assert make(model_name="some/other-model").model_name == "some/other-model"
    monkeypatch.setenv(EMBEDDING_MODEL_ENV_VAR, "env/model")
    assert make().model_name == "env/model"
    assert make(model_name="arg/model").model_name == "arg/model"


def test_invalid_configuration_is_rejected():
    with pytest.raises(ValueError):
        make(batch_size=0)
    with pytest.raises(ValueError):
        make(model_name="   ")


def test_model_version_has_model_name_and_library_version():
    assert make().model_version == f"{DEFAULT_EMBEDDING_MODEL}+sentence-transformers-9.9.9"


def test_model_version_reports_missing_library(monkeypatch):
    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)
    with pytest.raises(EmbedderUnavailableError, match="not installed"):
        make().model_version


def test_model_is_not_loaded_until_first_use_and_loaded_once():
    factory = CountingFactory()
    instance = make(factory)
    assert factory.calls == 0
    assert instance.dim == 384  # known dimension, no load needed
    assert factory.calls == 0
    instance.embed(["one"])
    instance.embed(["two", "three"])
    instance.embed(["four"])
    assert factory.calls == 1
    assert factory.last_args == (DEFAULT_EMBEDDING_MODEL, None)


def test_unknown_model_dimension_comes_from_the_loaded_model():
    factory = CountingFactory(dim=16)
    instance = make(factory, model_name="some/small-model")
    assert instance.dim == 16
    assert factory.calls == 1
    assert len(instance.embed(["text"])[0]) == 16


def test_single_text_embedding_has_384_dimensions():
    vectors = make().embed(["Should I accept the internship?"])
    assert len(vectors) == 1
    assert len(vectors[0]) == 384
    assert all(isinstance(value, float) for value in vectors[0])


def test_batch_embedding_returns_one_vector_per_text_in_order():
    factory = CountingFactory()
    texts = ["first decision", "second decision", "قررت أبدأ أتعلم لغة جديدة"]
    vectors = make(factory).embed(texts)
    assert len(vectors) == 3
    assert all(len(vector) == 384 for vector in vectors)
    assert factory.model.encode_calls[0][0] == texts  # one batch, same order
    assert vectors[0] != vectors[1]


def test_same_text_gives_same_vector():
    instance = make()
    assert instance.embed(["repeat me"]) == instance.embed(["repeat me"])


def test_vectors_are_normalized_even_if_the_model_is_not():
    vectors = make().embed(["a", "b", "c"])
    norms = numpy.linalg.norm(numpy.asarray(vectors), axis=1)
    assert numpy.allclose(norms, 1.0, atol=1e-6)


def test_encode_is_asked_for_normalized_vectors_and_uses_batch_size():
    factory = CountingFactory()
    make(factory, batch_size=8).embed(["x"])
    kwargs = factory.model.encode_calls[0][1]
    assert kwargs["normalize_embeddings"] is True
    assert kwargs["batch_size"] == 8


def test_empty_list_returns_empty_list_without_loading():
    factory = CountingFactory()
    assert make(factory).embed([]) == []
    assert factory.calls == 0


@pytest.mark.parametrize("bad", ["", "   ", "\n\t"])
def test_empty_or_blank_text_is_rejected(bad):
    with pytest.raises(ValueError, match="empty"):
        make().embed(["fine", bad])


def test_invalid_input_types_are_rejected():
    instance = make()
    with pytest.raises(TypeError):
        instance.embed("a single string, not a list")
    with pytest.raises(TypeError):
        instance.embed(["ok", 5])
    with pytest.raises(TypeError):
        instance.embed(None)


def test_missing_library_gives_a_clear_error():
    def factory(name, device):
        raise ImportError("No module named 'sentence_transformers'")

    with pytest.raises(EmbedderUnavailableError, match="pip install sentence-transformers"):
        make(factory).embed(["text"])


def test_model_load_failure_gives_a_clear_error_and_can_be_retried():
    state = {"fail": True}
    model = FakeModel()

    def flaky(name, device):
        if state["fail"]:
            raise OSError("model files not found")
        return model

    instance = make(flaky)
    with pytest.raises(EmbedderUnavailableError, match="could not load embedding model"):
        instance.embed(["text"])
    state["fail"] = False
    assert len(instance.embed(["text"])[0]) == 384


def test_wrong_model_dimension_for_the_known_model_is_an_error():
    with pytest.raises(EmbedderUnavailableError, match="expected 384"):
        make(CountingFactory(dim=768)).embed(["text"])


@pytest.mark.parametrize(
    "broken",
    [
        numpy.array([[numpy.nan] * 384]),
        numpy.zeros((1, 384)),
        numpy.ones((2, 384)),
    ],
)
def test_bad_model_output_is_rejected(broken):
    factory = CountingFactory()
    factory.model.encode = lambda texts, **kwargs: broken
    with pytest.raises(ValueError):
        make(factory).embed(["text"])


def _real_model_available():
    try:
        import sentence_transformers  # noqa: F401
        from huggingface_hub import try_to_load_from_cache
    except ImportError:
        return False
    cached = try_to_load_from_cache(DEFAULT_EMBEDDING_MODEL, "config.json")
    return isinstance(cached, str)


@pytest.mark.skipif(
    not _real_model_available(),
    reason="real embedding model is not downloaded on this machine",
)
def test_real_model_structure():
    """Structural checks only: size, normalization and determinism."""
    instance = SentenceTransformerEmbedder()
    vectors = instance.embed(["I decided to move to another city.", "قررت أغيّر شغلي."])
    assert instance.dim == 384
    assert [len(vector) for vector in vectors] == [384, 384]
    assert numpy.allclose(numpy.linalg.norm(numpy.asarray(vectors), axis=1), 1.0, atol=1e-5)
    assert instance.embed(["I decided to move to another city."])[0] == pytest.approx(
        vectors[0], abs=1e-5
    )
    assert embedder_module.DEFAULT_EMBEDDING_MODEL in instance.model_version
