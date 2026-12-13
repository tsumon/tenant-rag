"""Offline parent-document A/B: whole-document truncation vs bounded chunks."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from eval.local_embedder import LocalSentenceTransformer
from eval.run_eval import dataset_manifest, load_golden, mrr, recall_at_k
from tenantrag import TenantRAG
from tenantrag.search import build_fts_query, rrf

TOP_K = 3
CANDIDATES = 50
KEY = "public-eval-local"


def chunks_for(text, tokenizer, maximum):
    """Split on token offsets; verify every re-tokenized substring fits."""
    def encode(s, **kwargs):
        return tokenizer(s, truncation=False, **kwargs)

    def fits(s):
        return len(encode(s, add_special_tokens=True)["input_ids"]) <= maximum

    if fits(text):
        return [text]
    offsets = encode(text, add_special_tokens=False, return_offsets_mapping=True)["offset_mapping"]
    capacity = maximum - tokenizer.num_special_tokens_to_add(pair=False)
    if not offsets or capacity < 1:
        raise ValueError("Cannot split with this tokenizer/model limit")
    chunks = []
    start = 0
    while start < len(offsets):
        end = min(start + capacity, len(offsets))
        while end > start:
            piece = text[offsets[start][0]:offsets[end - 1][1]].strip()
            if piece and fits(piece):
                break
            end -= 1
        if end == start:
            raise ValueError("A token span cannot be represented within the model limit")
        chunks.append(piece)
        start = end
    return chunks


def rank_parents(ids, scores, limit=CANDIDATES):
    """Apply the candidate cap after collapsing all chunks of each document."""
    best = {}
    for parent, score in zip(ids, scores, strict=True):
        score = float(score)
        if score > best.get(parent, 0.0):
            best[parent] = score
    return sorted(best, key=lambda parent: (-best[parent], parent))[:limit]


def paired(rows, metric):
    deltas = [row["chunks"][metric] - row["whole"][metric] for row in rows]
    return {
        "whole": statistics.mean(row["whole"][metric] for row in rows),
        "chunks": statistics.mean(row["chunks"][metric] for row in rows),
        "wins": sum(delta > 1e-12 for delta in deltas),
        "losses": sum(delta < -1e-12 for delta in deltas),
        "ties": sum(abs(delta) <= 1e-12 for delta in deltas),
    }


def compare(docs, queries, embedder):
    import numpy as np

    def embed(texts):
        for start in range(0, len(texts), 32):
            yield from embedder.embed(texts[start:start + 32])

    def matrix(texts):
        return np.asarray(list(embed(texts)), dtype=np.float32)

    class LexicalIndex:
        embedding_identity = {"provider": "fixture", "model": "constant", "revision": "v1"}
        dim = 1
        def embed(self, texts):
            return [[1.0] for _ in texts]

    ids = [doc["doc_id"] for doc in docs]
    texts = [doc["text"] for doc in docs]
    query_matrix = matrix([query["query"] for query in queries])
    chunk_ids, pieces = [], []
    for parent, value in zip(ids, texts, strict=True):
        parts = chunks_for(value, embedder.model.tokenizer, embedder.model.max_seq_length)
        chunk_ids.extend([parent] * len(parts))
        pieces.extend(parts)

    rows, profiles = [], {}
    with tempfile.TemporaryDirectory() as tmp, TenantRAG(
        str(Path(tmp) / "shared-fts.db"), embedder=LexicalIndex()
    ) as rag:
        rag.register("public-ab", KEY, quota_docs=max(10000, len(docs)))
        for parent, value in zip(ids, texts, strict=True):
            rag.index(KEY, value, doc_id=parent)
        fts = []
        fts_seconds = []
        for query in queries:
            start = time.perf_counter()
            expression = build_fts_query(query["query"])
            fts.append([doc_id for doc_id, _ in rag.store.fts_search(
                "public-ab", expression, CANDIDATES)] if expression else [])
            fts_seconds.append(time.perf_counter() - start)
        shared_index_bytes = sum(path.stat().st_size for path in Path(tmp).iterdir())
        for query in queries:
            rows.append({"id": query["id"], "expected": query["expected"]})
        for name, parent_ids, inputs in (("whole", ids, texts), ("chunks", chunk_ids, pieces)):
            start = time.perf_counter()
            vectors = matrix(inputs)
            embedding_seconds = time.perf_counter() - start
            latencies = []
            for row, qvec, lexical in zip(rows, query_matrix, fts, strict=True):
                start = time.perf_counter()
                vector = rank_parents(parent_ids, vectors @ qvec)
                hits = rrf([vector, lexical])[:TOP_K]
                latencies.append(time.perf_counter() - start)
                row[name] = {
                    "ids": [doc_id for doc_id, _ in hits],
                    "recall_at_3": recall_at_k(row["expected"], hits, TOP_K),
                    "mrr_at_3": mrr(row["expected"], hits),
                }
            profiles[name] = {
                "vector_rows": len(inputs), "vector_matrix_bytes": vectors.nbytes,
                "document_embedding_seconds": embedding_seconds,
                "vector_and_fusion_p50_ms": 1000 * statistics.median(latencies),
                "vector_and_fusion_p95_ms": 1000 * sorted(latencies)[int(.95 * (len(latencies) - 1))],
            }
            del vectors
    return {
        "queries": len(rows), "rows": rows, "profiles": profiles,
        "shared_fts_fixture_bytes_including_sqlite_overhead": shared_index_bytes,
        "shared_fts_p50_ms": 1000 * statistics.median(fts_seconds),
        "paired": {key: paired(rows, key) for key in ("recall_at_3", "mrr_at_3")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--model-path", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("--output must be a new file")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")

    def deny(*a, **k):
        raise RuntimeError("Network disabled during comparison")

    docs, queries = load_golden(args.golden)
    manifest = dataset_manifest(args.golden, docs, queries, args.manifest)
    socket.create_connection = socket.getaddrinfo = socket.socket.connect = socket.socket.connect_ex = deny
    model = LocalSentenceTransformer(args.model_path)
    report = compare(docs, queries, model)
    report.update({
        "schema": "tenant-rag-parent-chunk-comparison-v1", "dataset": manifest,
        "model": model.fingerprint, "runtime": model.runtime, "model_settings": model.settings,
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "settings": {"chunk_overlap": 0, "candidate_documents": CANDIDATES, "top_k": TOP_K, "rrf_k": 60},
    })
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False, indent=2, allow_nan=False)
        out.write("\n")
    print(json.dumps(report["paired"], indent=2))


if __name__ == "__main__":
    main()
