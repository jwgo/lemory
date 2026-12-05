"""EngramaBench, Korean translation -> same vault layout and gold as `engrama`.

The English conversations, questions, expected answers and adversarial notes
were machine-translated into Korean (Claude Haiku, one block per message;
names, organisations, products, numbers and dates kept as written). Ids,
timestamps, spaces and evidence lists are untouched, so gold notes and units
are the English set's one for one and the two can be compared question by
question. The translation is a local derivative: it is not shipped, only the
id manifest is.

Expected input: <eval>/data/engrama_ko/datasets/full_v1/{conversations,queries}.json
(same schema as the English files).
"""
from __future__ import annotations

from pathlib import Path

import ds_engrama

NAME = "engrama_ko"
SRC = "data/engrama_ko/datasets/full_v1"
ABSTAIN_ANSWER = "질문의 전제가 사용자의 기록에 없습니다."


def prepare(root: Path) -> None:
    ds_engrama.build(root, NAME, SRC, ABSTAIN_ANSWER,
                     "julianacunadc/engramabench datasets/full_v1 (MIT), Korean machine "
                     "translation (local derivative, not distributed)")
