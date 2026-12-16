"""Task 5: Qdrant dense + BM25 retrieval with a small ONNX reranker."""

from collections import defaultdict
from functools import lru_cache
from uuid import NAMESPACE_URL, uuid5

from app.config import settings
from app.schemas import PageData

COLLECTION = "document_chunks_v1"


def reciprocal_rank_fusion(rankings: list[list[str]]) -> list[str]:
    scores = defaultdict(float)
    for ranking in rankings:
        for position, key in enumerate(ranking, 1):
            scores[key] += 1 / (60 + position)
    return sorted(scores, key=lambda key: (-scores[key], key))


def chunks(pages: list[PageData]):
    for page in pages:
        words = page.text.split()
        for offset in range(0, len(words), 200):
            yield {"page": page.number, "sheet": page.sheet, "text": " ".join(words[offset : offset + 250])}
            if offset + 250 >= len(words):
                break


@lru_cache(maxsize=1)
def models():
    from fastembed import SparseTextEmbedding, TextEmbedding
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    options = {"cache_dir": settings().model_cache, "threads": settings().ocr_threads}
    return (
        TextEmbedding(settings().embedding_model, **options),
        SparseTextEmbedding("Qdrant/bm25", **options),
        TextCrossEncoder(settings().reranker_model, **options),
    )


@lru_cache(maxsize=1)
def vector_client():
    from qdrant_client import QdrantClient

    return QdrantClient(url=settings().qdrant_url, timeout=30)


def index_document(document_id: str, filename: str, pages: list[PageData], invoices: list[dict]):
    from qdrant_client import models as qm

    client = vector_client()
    dense, sparse, _ = models()
    if not client.collection_exists(COLLECTION):
        try:
            client.create_collection(
                COLLECTION,
                vectors_config={"dense": qm.VectorParams(size=384, distance=qm.Distance.COSINE)},
                sparse_vectors_config={"sparse": qm.SparseVectorParams(modifier=qm.Modifier.IDF)},
            )
            client.create_payload_index(COLLECTION, "document_id", qm.PayloadSchemaType.KEYWORD)
        except Exception:
            if not client.collection_exists(COLLECTION):
                raise
    records = list(chunks(pages))
    for invoice in invoices:
        text = "\n".join(
            f"{key}: {value}" for key, value in invoice.items() if key not in {"sources", "uncertain_fields"}
        )
        records.extend(chunks([PageData(number=0, source="invoice", text=text)]))
    # Remove obsolete chunks after a correction; failures stay visible as index_status=failed.
    client.delete(
        COLLECTION,
        qm.FilterSelector(
            filter=qm.Filter(
                must=[qm.FieldCondition(key="document_id", match=qm.MatchValue(value=document_id))]
            )
        ),
        wait=True,
    )
    for offset in range(0, len(records), 32):
        batch = records[offset : offset + 32]
        texts = [r["text"] for r in batch]
        points = [
            qm.PointStruct(
                id=str(uuid5(NAMESPACE_URL, f"{document_id}:{offset + i}")),
                vector={
                    "dense": d.tolist(),
                    "sparse": qm.SparseVector(indices=s.indices.tolist(), values=s.values.tolist()),
                },
                payload=record | {"document_id": document_id, "filename": filename},
            )
            for i, (record, d, s) in enumerate(zip(batch, dense.embed(texts), sparse.embed(texts)))
        ]
        client.upsert(COLLECTION, points, wait=True)


def hybrid_search(query: str, limit: int = 10, document_id: str | None = None, rerank: bool = True):
    from qdrant_client import models as qm

    dense, sparse, ranker = models()
    client = vector_client()
    if not client.collection_exists(COLLECTION):
        return []
    dv, sv = next(dense.query_embed(query)), next(sparse.query_embed(query))
    filter_ = (
        qm.Filter(must=[qm.FieldCondition(key="document_id", match=qm.MatchValue(value=document_id))])
        if document_id
        else None
    )
    batches = client.query_batch_points(
        COLLECTION,
        requests=[
            qm.QueryRequest(query=dv.tolist(), using="dense", filter=filter_, limit=30, with_payload=True),
            qm.QueryRequest(
                query=qm.SparseVector(indices=sv.indices.tolist(), values=sv.values.tolist()),
                using="sparse",
                filter=filter_,
                limit=30,
                with_payload=True,
            ),
        ],
    )
    lookup = {str(point.id): point.payload for batch in batches for point in batch.points}
    ordering = reciprocal_rank_fusion([[str(p.id) for p in batch.points] for batch in batches])[:20]
    records = [lookup[key] for key in ordering]
    if rerank and records:
        scores = list(ranker.rerank(query, [record["text"] for record in records]))
        records = [
            record | {"score": float(score)}
            for record, score in sorted(zip(records, scores), key=lambda pair: pair[1], reverse=True)
        ]
    return records[:limit]
