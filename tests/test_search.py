def test_rrf_rewards_agreement_without_comparing_raw_scores():
    from app.search import reciprocal_rank_fusion

    result = reciprocal_rank_fusion([["a", "b", "c"], ["b", "d", "a"]])
    assert result[0] == "b"
    assert set(result) == {"a", "b", "c", "d"}


def test_chunking_keeps_tail_and_page_reference():
    from app.schemas import PageData
    from app.search import chunks

    parts = list(chunks([PageData(number=7, text="word " * 1000 + "TAIL", source="digital")]))
    assert len(parts) > 1
    assert all(part["page"] == 7 for part in parts)
    assert "TAIL" in parts[-1]["text"]


def test_real_hybrid_retrieval_and_correction_reindex(monkeypatch):
    import os

    import pytest

    if not os.getenv("RUN_SEARCH_TESTS"):
        pytest.skip("Set RUN_SEARCH_TESTS=1 with a running Qdrant and downloaded models")
    from uuid import uuid4

    from qdrant_client import models as qm

    from app.config import settings
    from app.schemas import PageData
    from app.search import COLLECTION, hybrid_search, index_document, vector_client

    settings.cache_clear()
    vector_client.cache_clear()
    identifier = str(uuid4())
    try:
        index_document(
            identifier,
            "consulting.pdf",
            [
                PageData(
                    number=1,
                    text="Acme consulting services, invoice INV-1042, total 110 USD",
                    source="digital",
                )
            ],
            [],
        )
        results = hybrid_search("consulting services", document_id=identifier)
        assert results and results[0]["document_id"] == identifier
        assert "score" in results[0]
        index_document(
            identifier, "consulting.pdf", [], [{"invoice_number": "CORRECTED-1042", "total": "120"}]
        )
        results = hybrid_search("CORRECTED-1042", document_id=identifier)
        assert results and "CORRECTED-1042" in results[0]["text"]
        assert all("INV-1042" not in result["text"] for result in results)
    finally:
        vector_client().delete(
            COLLECTION,
            qm.FilterSelector(
                filter=qm.Filter(
                    must=[qm.FieldCondition(key="document_id", match=qm.MatchValue(value=identifier))]
                )
            ),
        )
