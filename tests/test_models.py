"""Exercise installed models on the same passages as the offline tests."""

from pathlib import Path

import httpx
import numpy as np
import pytest

from crawlstr.ai.embedding import EmbeddingModel
from crawlstr.config import EmbeddingConfig
from crawlstr.records.evidence import extract_entity


@pytest.fixture(scope="module")
def embedding_model():
    settings = EmbeddingConfig(timeout=180)
    with EmbeddingModel.open(settings) as model:
        try:
            model.embed(["Funding opportunities"])
        except httpx.ConnectError as exc:
            pytest.skip(f"Embedding server unavailable: {exc}")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {404, 502, 503, 504}:
                pytest.skip(f"Embedding model unavailable: {exc}")
            raise
        yield model


def test_multilingual_embedding_preserves_batch_order_and_dimension(embedding_model):
    texts = (
        (Path(__file__).parent / "fixtures/portal/conditions.txt")
        .read_text()
        .split("\n\n")
    )
    vectors = np.array(embedding_model.embed([*texts, texts[0]]))
    assert vectors.shape == (4, embedding_model.config.dimensions)
    assert np.isfinite(vectors).all()
    assert (np.linalg.norm(vectors, axis=1) > 0).all()
    assert np.array_equal(vectors[0], vectors[3])
    assert not np.array_equal(vectors[0], vectors[1])
    assert np.array_equal(embedding_model.embed(texts[::-1]), vectors[:3][::-1])


def test_repeated_evidence_preserves_both_origins(decision_client):
    text = "You must be based at a UK research organisation eligible for UK Research and Innovation (UKRI) Funding."
    sources = [
        {
            "text": text,
            "chunk_id": 21,
            "source": {"kind": "html", "heading": "Who can apply"},
        },
        {
            "text": text,
            "chunk_id": 35,
            "source": {"kind": "document", "page_start": 4, "title": "Terms"},
        },
    ]
    groups = extract_entity(
        sources,
        "Eligibility criteria",
        decision_client,
        min_found=0,
        min_relevance=0,
        context_limit=500,
    )
    assert len(groups) == 1
    group = groups[0]
    assert group["span"] == text and group["chunk_id"] == 21
    assert [
        (hit["chunk_id"], hit["source"]["page_start"]) for hit in group["covered"]
    ] == [(35, 4)]
