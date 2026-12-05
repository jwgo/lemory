"""mteb/AutoRAGRetrieval (MIT; 720 documents = PDF pages parsed from five
Korean business domains, 114 queries, one relevant page each) -> one vault,
one note per corpus document (see beir_common for the like-for-like rules).

Published reference (NDCG@10, embedder-only, MTEB): dragonkue/multilingual-
e5-small-ko-v2 0.85623, intfloat/multilingual-e5-small 0.80068 (model card of
dragonkue/multilingual-e5-small-ko-v2, fetched 2026-12-04).
Split unit: the source PDF ("<domain> - <file>.pdf"), never single queries.
"""
from __future__ import annotations

from pathlib import Path

from beir_common import prepare_beir, qrels_from_rows, read_jsonl_any, source_info

NAME = "autorag"
BASE = "data/autorag"


def _pdf(doc_id: str) -> str:
    return doc_id.rsplit(" - ", 1)[0]


def prepare(root: Path) -> None:
    base = Path(root) / BASE
    corpus = read_jsonl_any(base / "corpus-test.jsonl")
    queries = {str(r["_id"]): r["text"] for r in read_jsonl_any(base / "queries-test.jsonl")}
    qrels = qrels_from_rows(read_jsonl_any(base / "qrels-test.jsonl"))
    src = source_info(root, NAME)
    prepare_beir(root, NAME, corpus, queries, qrels, group_of_doc=_pdf,
                 type_of_query=lambda qid, gold: qid.split("_", 1)[-1],
                 manifest_extra={"source": "mteb/AutoRAGRetrieval (MIT) corpus/queries/qrels test, "
                                 "via HF datasets-server JSON rows", "licence": "MIT",
                                 "repo_sha_at_fetch": src.get("repo_sha_at_fetch"),
                                 "files": src.get("files"),
                                 "published": {"metric": "NDCG@10 (MTEB, document level)",
                                               "dragonkue/multilingual-e5-small-ko-v2": 0.85623,
                                               "intfloat/multilingual-e5-small": 0.80068,
                                               "source": "huggingface.co/dragonkue/multilingual-e5-small-ko-v2 "
                                                         "model card (fetched 2026-12-04)"}},
                 meta_extra={"split_unit": "source PDF"})
