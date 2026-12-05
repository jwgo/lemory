"""taeminlee/Ko-StrategyQA dev (the MTEB Ko-StrategyQA task: 9,251 Wikipedia
paragraphs machine-translated to Korean, 592 dev queries, 1,145 qrels) ->
one vault, one note per paragraph ('# title' + text, as MTEB embeds it).

LICENCE: the repo has no licence tag (upstream StrategyQA is MIT; the Korean
translation's terms are unstated) and the text is TRANSLATED, not native
Korean. Local evaluation only; nothing but this loader and the manifest goes
into the repo.

Published reference (NDCG@10, MTEB, embedder-only): dragonkue/multilingual-
e5-small-ko-v2 0.76849, intfloat/multilingual-e5-small 0.75157 (model card,
fetched 2026-12-04). Split unit: Wikipedia article (corpus id '<title>-<n>')
joined with the StrategyQA question a decomposed query came from
('<qid>_<n>'), so no article or source question straddles dev/held-out.
"""
from __future__ import annotations

from pathlib import Path

from beir_common import prepare_beir, qrels_from_tsv, read_jsonl_any, source_info

NAME = "ko_strategyqa"
BASE = "data/ko_strategyqa"


def prepare(root: Path) -> None:
    base = Path(root) / BASE
    corpus = read_jsonl_any(base / "corpus.jsonl")
    qrels = qrels_from_tsv(base / "qrels" / "dev.tsv")
    queries = {str(r["_id"]): r["text"] for r in read_jsonl_any(base / "queries.jsonl")
               if str(r["_id"]) in qrels}
    src = source_info(root, NAME)
    prepare_beir(root, NAME, corpus, queries, qrels,
                 group_of_doc=lambda c: "art:" + c.rsplit("-", 1)[0],
                 type_of_query=lambda qid, gold: "multi-doc" if len(gold) > 1 else "single-doc",
                 query_groups=lambda qid: ["q:" + qid.rsplit("_", 1)[0]],
                 manifest_extra={"source": "taeminlee/Ko-StrategyQA corpus.jsonl, queries.jsonl, "
                                 "qrels/dev.tsv", "licence": "NONE TAGGED (translated from MIT "
                                 "StrategyQA); local use only",
                                 "repo_sha_at_fetch": src.get("repo_sha_at_fetch"),
                                 "files": src.get("files"),
                                 "published": {"metric": "NDCG@10 (MTEB, document level)",
                                               "dragonkue/multilingual-e5-small-ko-v2": 0.76849,
                                               "intfloat/multilingual-e5-small": 0.75157,
                                               "source": "huggingface.co/dragonkue/multilingual-e5-small-ko-v2 "
                                                         "model card (fetched 2026-12-04)"}},
                 meta_extra={"split_unit": "Wikipedia article + source StrategyQA question",
                             "translated": True})
