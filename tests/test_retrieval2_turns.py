"""RETRIEVAL-2: speaker-turn chunking, roles, standing instructions,
role-aware ranking and the scoped upgrade re-chunk."""

from __future__ import annotations

import pytest

from lemory.ingestion.markdown import (
    TURN_AI, TURN_MARKS, TURN_PIN, TURN_USER, chunk_note, parse_turns,
    standing_excerpt, standing_instruction)
from lemory.retrieval.search import asks_about_assistant
from lemory.storage import Store

LONG_REPLY = "\n\n".join(
    f"### Step {i}\n\n" + ("This paragraph explains the step in detail. " * 8).strip()
    for i in range(1, 7))

EN_CHAT = (
    "# Session 01 (2024-03-15)\n\n"
    "**User**: My budget app uses Flask 2.3 and I deploy on Fly.io.\n\n"
    f"**Assistant**: Great, here is a plan.\n\n{LONG_REPLY}\n\n"
    "**Note**: this bold run-in belongs to the reply, not a speaker.\n\n"
    "**User**: Always include version numbers when I ask about libraries.\n\n"
    "**Assistant**: Understood, I will include version numbers.\n\n"
    "**User**: thanks!\n\n"
)

KO_CHAT = (
    "# 대화 0001 (2023/04/10)\n\n"
    "**나**: 지난주에 강아지 이름을 보리로 정했어.\n\n"
    "**AI**: 보리라니 귀여운 이름이네요! 강아지와 함께하는 생활에 도움이 될 만한 팁을 "
    "몇 가지 알려드릴게요.\n\n1. 산책: 매일 정해진 시간에 산책하세요.\n\n"
    "2. 사료: 연령에 맞는 사료를 고르세요.\n\n"
    "**나**: 앞으로는 답변을 항상 세 줄로 요약해 줘.\n\n"
    "**AI**: 네, 앞으로 세 줄로 요약해 드릴게요.\n\n"
)

KAKAO_DAY = (
    "# 우리방 · 2026-11-18 (수)\n\n"
    "*— 오후 3시 05분 —*\n\n"
    "**민수**: 캐시는 Redis로 가는 게 어떨까요?\n\n"
    "**나**: 좋아요 세션 저장소도 같이 쓰죠\n\n"
    "**지은**: 앞으로는 회의록 꼭 올려 주세요\n\n"
    "**민수**: 넵\n\n"
    "**나**: 내일 3시에 배포합니다\n\n"
    "**지은**: 확인했어요\n\n"
)


# ------------------------------------------------------------------ parsing

def test_marks_literals_match_store():
    assert (TURN_USER, TURN_PIN, TURN_AI) == (
        Store.TURN_USER, Store.TURN_PIN, Store.TURN_AI)
    assert TURN_MARKS == Store.TURN_MARKS


def test_parse_english_ai_chat_keeps_reply_headings_and_runins_inside():
    lay = parse_turns(EN_CHAT)
    assert lay is not None
    assert [t.speaker for t in lay.turns] == [
        "User", "Assistant", "User", "Assistant", "User"]
    reply = lay.turns[1].raw
    assert "### Step 6" in reply and "**Note**" in reply  # not new sections/speakers
    assert all(t.heading == "Session 01 (2024-03-15)" for t in lay.turns)


def test_parse_korean_ai_chat_and_list_items_are_not_speakers():
    lay = parse_turns(KO_CHAT)
    assert lay is not None
    assert [t.speaker for t in lay.turns] == ["나", "AI", "나", "AI"]
    assert "2. 사료" in lay.turns[1].raw


def test_parse_plain_role_lines_and_code_fences():
    body = ("# Session 1 (2023-05-01)\n\n"
            "user: How do I add a db user?\n"
            "assistant: Use this config:\n```yaml\nuser: root\npassword: x\n```\n"
            "Then restart.\n"
            "user: thanks, it works now with the new password\n"
            "assistant: Glad it works.\n")
    lay = parse_turns(body)
    assert lay is not None
    assert [t.speaker for t in lay.turns] == ["user", "assistant", "user", "assistant"]
    assert "user: root" in lay.turns[1].raw  # inside the fence: not a turn


def test_human_human_chat_keeps_the_legacy_path():
    # KakaoTalk rooms: no AI speaker → no turn layout, no roles, no pins (even
    # for '앞으로는 … 올려 주세요'), chunks byte-identical to turns=False
    assert parse_turns(KAKAO_DAY) is None
    chunks = chunk_note(KAKAO_DAY, turns=True)
    assert chunks == chunk_note(KAKAO_DAY, turns=False)
    assert not any(m in h for h, _ in chunks for m in TURN_MARKS)
    # a group room where a bot chimes in once is still a human–human chat
    room = KAKAO_DAY + "**민수**: 오늘 회의 몇 시죠?\n\n**챗봇**: 회의는 오후 4시입니다.\n\n"
    assert parse_turns(room) is None


@pytest.mark.parametrize("body", [
    "요약입니다.\n\n결론: 매출이 올랐다.\n\n메모: 회의는 목요일.\n\n계획을 다시 세운다.\n",
    # a glossary of bold run-ins is not a conversation
    "# 단어장\n\n**사과**: apple\n\n**배**: pear\n\n**포도**: grape\n\n**감**: persimmon\n",
    "Note: one\n\nTip: two\n\nNote: three\n\nTip: four\n",  # plain labels need role words
])
def test_non_chat_notes_are_not_turn_layout(body):
    assert parse_turns(body) is None
    assert chunk_note(body, turns=True) == chunk_note(body, turns=False)


# ----------------------------------------------------------------- chunking

def test_short_user_turn_never_shares_a_chunk_with_the_long_reply():
    chunks = chunk_note(EN_CHAT, chunk_chars=500, turns=True)
    fact = [(h, t) for h, t in chunks if "Flask 2.3" in t]
    assert len(fact) == 1
    h, t = fact[0]
    assert h.endswith(f"{TURN_USER} User") and "Step 1" not in t
    reply = [t for h, t in chunks if h.endswith(f"{TURN_AI} Assistant")]
    assert len(reply) >= 3 and all(len(t) <= 750 for t in reply)  # split on its own
    # every line of the note is indexed exactly once (no packed duplicate layer)
    allt = "\n".join(t for _, t in chunks)
    assert allt.count("Flask 2.3") == 1 and "thanks!" in allt


def test_standing_instruction_turn_is_pinned():
    chunks = chunk_note(EN_CHAT, turns=True)
    pins = [t for h, t in chunks if h.endswith(f"{TURN_PIN} User")]
    assert pins == ["User: Always include version numbers when I ask about libraries."]
    ko = chunk_note(KO_CHAT, turns=True)
    assert [t for h, t in ko if TURN_PIN in h] == ["나: 앞으로는 답변을 항상 세 줄로 요약해 줘."]
    # the AI agreeing ('앞으로 … 드릴게요') is never a user instruction
    assert all(TURN_PIN not in h for h, t in ko if "드릴게요" in t)
    # a huge pinned turn (a paste) pins its opening piece only
    big = EN_CHAT.replace("libraries.\n", "libraries.\n\n" + LONG_REPLY + "\n", 1)
    roles = [h.rsplit(" ", 2)[-2] for h, _ in chunk_note(big, chunk_chars=400, turns=True)
             if h.endswith(" User")]
    assert roles.count(TURN_PIN) == 1 and roles.count(TURN_USER) >= 3


@pytest.mark.parametrize("text,want", [
    ("User: Always format dates as mm/dd/yyyy.", True),
    ("User: From now on, answer in Korean please.", True),
    ("User: I'm keeping the app small, so I prefer minimal dependencies.", True),
    ("나: 앞으로는 존댓말로 답해 줘.", True),
    ("나: 예산 부담이 적은 숙소를 선호해.", True),
    ("나: 절대 이모지 쓰지 마.", True),
    ("User: I always forget my keys at the gym.", False),
    ("User: Should I always use HTTPS for local dev?", False),
    ("나: 오늘 날씨 알려줘.", False),
    ("나: 늘 먹던 메뉴가 지겨웠는데 여동생이 머신을 줘서 써 보고 싶어.", False),
])
def test_standing_instruction_patterns(text, want):
    assert standing_instruction(text) is want


def test_standing_excerpt_keeps_the_instruction_sentence():
    t = "User: " + "I am building a dashboard for my team. " * 20 + \
        "Always include version numbers when I ask about libraries."
    ex = standing_excerpt(t, 200)
    assert ex.startswith("User: ") and "Always include version numbers" in ex
    assert len(ex) <= 200


# ------------------------------------------------------------ role awareness

@pytest.mark.parametrize("q,want", [
    ("Can you remind me what you recommended for the sealant?", True),
    ("What was the fifth bottle you suggested?", True),
    ("바티칸 근처 델리 이름을 다시 알려줄 수 있을까? 전에 나눈 대화에서 추천해 줬던 곳", True),
    ("토마토 주스와 레몬주스를 섞어 바르라고 하셨는데, 얼마나 오래 두라고 하셨죠?", True),
    ("What is my dog's name?", False),
    ("내 강아지 이름이 뭐였지?", False),
])
def test_asks_about_assistant(q, want):
    assert asks_about_assistant(q) is want


def test_turn_role_from_heading():
    assert Store.turn_role(f"Session 01 > {TURN_USER} 나") == "user"
    assert Store.turn_role(f"{TURN_PIN} User") == "pin"
    assert Store.turn_role(f"S > {TURN_AI} AI") == "ai"
    assert Store.turn_role("Overview > Decisions") == ""
    assert Store.turn_role(Store.BURST_HEADING) == ""


# ------------------------------------------------------- engine integration

def _engine(tmp_path, fakes, vault, **over):
    from lemory.config import LemoryConfig
    from lemory.engine import Engine

    dim, fake = fakes
    cfg = LemoryConfig(vault=vault, data_dir=tmp_path / "data", embed_dim=dim,
                       gemini_api_key="test", **over)
    return Engine(cfg, llm=fake())


def _rows(eng, path):
    doc = eng.store.get_doc_by_path(path)
    return [tuple(r) for r in eng.store.conn().execute(
        "SELECT id, ord, heading, text, vec FROM chunks WHERE doc_id=? ORDER BY ord",
        (doc.id,))]


def test_upgrade_rechunks_only_conversation_notes(tmp_path, fakes):
    v = tmp_path / "v"
    v.mkdir()
    (v / "doc.md").write_text("# 문서\n\n" + "전세 보증금 반환 절차를 정리한 문서입니다. " * 60,
                              encoding="utf-8")
    (v / "chat.md").write_text(EN_CHAT, encoding="utf-8")
    old = _engine(tmp_path, fakes, v, chat_turn_chunking=False)
    old.index()
    doc_before = _rows(old, "doc.md")
    assert not any(Store.turn_role(h) for _, _, h, _, _ in _rows(old, "chat.md"))
    old.store.set_meta("turn_chunk_v", "0")  # an index built before turn chunking
    old.close()

    new = _engine(tmp_path, fakes, v)
    rep = new.index()
    assert (rep.updated, rep.unchanged) == (1, 1)
    assert _rows(new, "doc.md") == doc_before  # same ids, text and vectors
    roles = {Store.turn_role(h) for _, _, h, _, _ in _rows(new, "chat.md")}
    assert {"user", "pin", "ai"} <= roles
    rep2 = new.index()
    assert (rep2.updated, rep2.unchanged) == (0, 2)
    new.close()

    # switching it off again re-chunks the chat note back, the document stays
    off = _engine(tmp_path, fakes, v, chat_turn_chunking=False)
    rep3 = off.index()
    assert (rep3.updated, rep3.unchanged) == (1, 1)
    assert _rows(off, "doc.md") == doc_before
    assert not any(Store.turn_role(h) for _, _, h, _, _ in _rows(off, "chat.md"))
    off.close()


ROLE_CHAT = (
    "# Session 03\n\n"
    "**User**: My sister Lena moved to Lisbon last spring.\n\n"
    "**Assistant**: Lisbon is lovely! Since your sister Lena moved to Lisbon, here are "
    "things Lena might enjoy in Lisbon: trams, pastries, the river walk, and Lisbon's "
    "museums. Lena could also explore Sintra near Lisbon.\n\n"
)
PEER_CHAT = (
    "# 단톡방\n\n**민수**: Lena moved to Lisbon?\n\n**지은**: yes Lena is in Lisbon now\n\n"
    "**민수**: nice\n\n**지은**: Lisbon has great food\n\n"
)


def test_role_prior_lifts_user_turns_only_and_stands_down(tmp_path, fakes):
    from lemory.retrieval.search import hybrid_search

    v = tmp_path / "v"
    v.mkdir()
    (v / "chat.md").write_text(ROLE_CHAT, encoding="utf-8")
    (v / "peer.md").write_text(PEER_CHAT, encoding="utf-8")
    eng = _engine(tmp_path, fakes, v)
    eng.index()

    def fused(q, prior):
        eng.cfg.turn_role_prior = prior
        res = hybrid_search(eng, q, k=10, graph=False)
        metas = eng.store.get_chunks(res.fused.keys())
        return {Store.turn_role(metas[c].heading) + str(c): s for c, s in res.fused.items()}

    q = "Where did my sister Lena move?"
    base, lifted = fused(q, 0.0), fused(q, 0.5)
    assert any(k.startswith("user") for k in base)
    for key, s in base.items():
        want = s * 1.5 if key.startswith(("user", "pin")) else s
        assert lifted[key] == pytest.approx(want)
    # a question about what the assistant said: no lift at all
    qa = "What did you suggest Lena could explore near Lisbon?"
    assert fused(qa, 0.5) == fused(qa, 0.0)
    eng.close()


def test_standing_instruction_leads_the_context_when_relevant(tmp_path, fakes):
    from lemory.retrieval.answer import STANDING_LABEL, compose, gather

    v = tmp_path / "v"
    v.mkdir()
    (v / "chat.md").write_text(EN_CHAT, encoding="utf-8")
    (v / "other.md").write_text("# Libraries\n\nThe project uses Flask and SQLAlchemy.\n",
                                encoding="utf-8")
    eng = _engine(tmp_path, fakes, v, standing_min_sim=0.3)
    eng.index()
    # (the fake embedder is bag-of-words: relevance = shared words)
    q = "When I ask about libraries, which version numbers does the project use?"
    hits, prompt = compose(eng, q, gather(eng, q))
    assert hits[0].heading == STANDING_LABEL
    assert "Always include version numbers" in hits[0].text
    assert prompt.index(STANDING_LABEL) < prompt.index("Flask and SQLAlchemy")
    assert sum(h.chunk_id == hits[0].chunk_id for h in hits) == 1  # not repeated
    # an unrelated question carries no instruction (similarity floor)
    eng.cfg.standing_min_sim = 0.99
    hits2, _ = compose(eng, q, gather(eng, q))
    assert all(h.heading != STANDING_LABEL for h in hits2)
    eng.cfg.standing_min_sim = 0.3
    eng.cfg.standing_max = 0  # off switch
    assert all(h.heading != STANDING_LABEL for h in compose(eng, q, gather(eng, q))[0])
    eng.cfg.standing_max = 3
    # editing the instruction out of the note retracts it
    (v / "chat.md").write_text(EN_CHAT.replace(
        "Always include version numbers when I ask about libraries.",
        "Libraries are listed in requirements.txt."), encoding="utf-8")
    eng.index()
    assert eng.store.turn_index()["pins"] == []
    eng.close()


def test_turn_hits_read_with_their_neighbouring_turns(tmp_path, fakes):
    from lemory.retrieval.answer import build_context, compose, gather

    v = tmp_path / "v"
    v.mkdir()
    (v / "chat.md").write_text(EN_CHAT, encoding="utf-8")
    (v / "doc.md").write_text("# Hosting\n\nFly.io hosts the Flask budget app.\n\n"
                              "A second paragraph about hosting costs.\n", encoding="utf-8")
    eng = _engine(tmp_path, fakes, v, standing_max=0)
    eng.index()
    q = "Which Flask version does my budget app on Fly.io use?"
    hits, prompt = compose(eng, q, gather(eng, q))
    user = next(h for h in hits if "Flask 2.3" in h.text)
    block = prompt.split("Flask 2.3", 1)[1].split("\n[", 1)[0]
    assert Store.turn_role(user.heading) == "user"
    assert "Great, here is a plan" in block  # the reply it drew rides along
    doc = [h for h in hits if h.path == "doc.md"]
    if doc:  # documents keep cfg.context_neighbors (off): no expansion
        assert build_context(doc, store=eng.store, turn_neighbor_chars=240) == \
            build_context(doc, store=eng.store)
    eng.close()


def test_document_with_emoji_headings_is_not_a_chat(tmp_path, fakes):
    # '## 📌 공지' / '## 👤 담당자' / '## 🤖 봇' in an ordinary note must not
    # become a standing instruction, a lifted user turn or a turn vault
    v = tmp_path / "v"
    v.mkdir()
    (v / "team.md").write_text(
        "# 팀 위키\n\n## 📌 공지\n\n앞으로는 회의록을 항상 공유 폴더에 올려 주세요.\n\n"
        "## 👤 담당자\n\n결제 모듈은 민수, 정산 배치는 지은이 맡는다.\n\n"
        "## 🤖 봇\n\n배포 알림 봇은 매일 오전 9시에 실행된다.\n", encoding="utf-8")
    eng = _engine(tmp_path, fakes, v, standing_min_sim=0.0)
    eng.index()
    heads = [r[0] for r in eng.store.conn().execute("SELECT heading FROM chunks")]
    assert any(Store.turn_role(h) for h in heads)  # the headings do look like marks
    ti = eng.store.turn_index()
    assert ti == {"docs": frozenset(), "pins": []}
    hits = eng.search("회의록 공유 폴더", k=5)
    assert hits and not any(eng.store.role_of(h) for h in hits)
    from lemory.retrieval.answer import STANDING_LABEL, compose, gather
    q = "회의록은 어디에 올리지?"
    assert all(h.heading != STANDING_LABEL for h in compose(eng, q, gather(eng, q))[0])
    eng.close()
