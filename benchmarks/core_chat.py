"""Conversation logs, meeting minutes and multi-turn follow-ups on a small
synthetic Korean vault (CORE measurement harness, not a published benchmark).

    python benchmarks/core_chat.py --root <scratch dir> [--tag base] [--cfg '{"k":v}']

Builds (once, deterministic) a vault of KakaoTalk-style day notes in the
importer's exact layout (`**이름**: …` paragraphs, `*— 오후 3시 05분 —*`
markers), meeting minutes with 안건/결정 사항/할 일 sections and a 담당자
table, and distractor notes. Then scores:

  chat      "who said X" / "when did we decide Y" / "what did 민수 say about
            Z last week": doc hit@1/@5, MRR, speaker visible in the top
            gold snippet
  minutes   "결정 사항" / "담당자" queries: doc hit@1, section@1 (the top
            gold hit's heading path names the asked-for section), row@1
            (the table/list row with the answer is in that chunk)
  multiturn follow-up turns scored with vs without `history` (hit@3)

Writes res-chat-<tag>.json under --root. Never touches benchmarks/work.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from datetime import date, timedelta
from pathlib import Path

SPEAKERS = ["민수", "지은", "현우", "나"]
FILLER = ["ㅋㅋㅋㅋ", "점심 뭐 먹지", "오늘 날씨 미쳤다", "ㅇㅇ", "확인했어요", "잠깐 회의 들어가요",
          "커피 사올 사람?", "퇴근하고 싶다", "ㅎㅎ 그러게요", "아 진짜요?", "넵", "좋아요 👍",
          "사진", "이모티콘", "내일 봬요", "수고하셨습니다"]

# (day offset from 2026-11-16, hh, mm, speaker, text) · the planted facts
FACTS = [
    (2, 14, 5, "현우", "캐시는 Redis로 가는 게 어떨까요? 세션 저장소도 같이 쓰고요"),
    (4, 10, 30, "민수", "결제 모듈은 토스페이먼츠로 바꾸는 게 수수료가 더 싸요"),
    (4, 10, 32, "지은", "그럼 정산 주기도 다시 봐야겠네요"),
    (7, 16, 40, "지은", "배포일은 12월 3일 수요일로 확정합시다"),
    (7, 16, 41, "민수", "좋아요 그럼 QA는 12월 1일까지 끝내는 걸로"),
    (9, 11, 15, "민수", "결제 모듈 환불 API가 타임아웃 나는 건 PG사 쪽 문제였어요"),
    (10, 9, 50, "현우", "로그 수집은 Loki 대신 OpenSearch로 가기로 했습니다"),
    (12, 15, 20, "나", "다음 회고는 판교 오피스 3층 회의실에서 해요"),
]

CHAT_QUERIES = [
    # (query, fact index, speaker that must be visible)
    ("Redis 캐시 쓰자고 한 사람 누구야?", 0, "현우"),
    ("결제 모듈 토스페이먼츠로 바꾸자고 누가 했지?", 1, "민수"),
    ("배포일 언제로 정했지?", 3, "지은"),
    ("QA 언제까지 끝내기로 했어?", 4, "민수"),
    ("지난주에 민수가 결제 모듈에 대해 뭐라고 했어?", 5, "민수"),
    ("로그 수집 뭐로 가기로 했지?", 6, "현우"),
    ("회고 어디서 하기로 했지?", 7, "나"),
    ("환불 API 타임아웃 원인이 뭐였지?", 5, "민수"),
]

MINUTES = {
    "회의/2026-11-18 주간회의.md": ("2026-11-18", [
        ("안건", "- 결제 모듈 교체 검토\n- 로그 수집 스택 정리\n- 12월 배포 일정"),
        ("결정 사항", "- 결제 PG사는 토스페이먼츠로 교체한다\n- 로그는 OpenSearch로 통합한다"),
        ("할 일", "| 담당자 | 할 일 | 기한 |\n|---|---|---|\n| 민수 | PG 계약서 검토 | 11/22 |\n"
                 "| 지은 | 정산 배치 수정 | 11/25 |\n| 현우 | OpenSearch 클러스터 구성 | 11/27 |"),
    ]),
    "회의/2026-11-25 주간회의.md": ("2026-11-25", [
        ("안건", "- 로그인 버그 재발\n- 배포 체크리스트\n- 신규 입사자 온보딩"),
        ("결정 사항", "- 로그인 세션 만료 시간을 30분에서 2시간으로 늘린다\n"
                     "- 배포는 12월 3일 수요일 오전 10시에 진행한다"),
        ("할 일", "| 담당자 | 할 일 | 기한 |\n|---|---|---|\n| 현우 | 로그인 버그 핫픽스 | 11/26 |\n"
                 "| 민수 | 배포 체크리스트 작성 | 11/30 |\n| 지은 | 온보딩 문서 정리 | 12/02 |"),
    ]),
    "회의/2026-11-20 디자인 리뷰.md": ("2026-11-20", [
        ("안건", "- 결제 화면 시안 리뷰\n- 다크 모드 색상"),
        ("결정 사항", "- 결제 버튼은 하단 고정으로 한다\n- 다크 모드 배경은 #121212"),
        ("할 일", "| 담당자 | 할 일 | 기한 |\n|---|---|---|\n| 지은 | 결제 화면 2차 시안 | 11/24 |"),
    ]),
}

MINUTES_QUERIES = [
    # (query, gold path, section, row/line substring)
    ("11월 25일 주간회의 결정 사항", "회의/2026-11-25 주간회의.md", "결정", "2시간"),
    ("로그인 버그 담당자 누구야?", "회의/2026-11-25 주간회의.md", "할 일", "로그인 버그 핫픽스"),
    ("정산 배치 수정은 누가 언제까지 해?", "회의/2026-11-18 주간회의.md", "할 일", "정산 배치"),
    ("디자인 리뷰에서 결제 버튼 어떻게 하기로 했어?", "회의/2026-11-20 디자인 리뷰.md", "결정",
     "하단 고정"),
    ("PG사 교체 결정", "회의/2026-11-18 주간회의.md", "결정", "토스페이먼츠"),
    ("OpenSearch 클러스터 구성 담당자", "회의/2026-11-18 주간회의.md", "할 일", "OpenSearch 클러스터"),
]

DISTRACTORS = {
    "독서/클린 아키텍처.md": "의존성 규칙: 소스 코드 의존성은 안쪽으로만 향한다. 결제, 주문 같은 도메인은 안쪽.",
    "개인/이사 계획.md": "12월 중순 이사. 결정 사항: 포장이사 업체는 A사. 담당자: 나.",
    "개인/운동 일지.md": "월수금 한강 러닝 5km. 지난주 기록 27분.",
    "업무/결제 시스템 개요.md": "# 결제 시스템\n결제 모듈은 PG 연동, 정산, 환불 API로 구성된다.",
    "업무/로그 정책.md": "로그 보존 기간 30일. 수집 스택은 팀 회의에서 정한다.",
}

# multi-turn: (history turns, follow-up question, gold path). Follow-ups are
# deliberately subject-less: on their own they cannot name the note.
def _a(text, *titles):
    return {"role": "assistant", "content": text,
            "sources": [{"n": i, "title": t} for i, t in enumerate(titles, 1)],
            "cited": list(range(1, len(titles) + 1))}


MULTITURN = [
    ([{"role": "user", "content": "Redis 캐시 쓰자고 한 사람 누구야?"},
      _a("현우입니다 [1].", "2026-11-18")],
     "그날 그 사람이 또 무슨 얘기 했어?", "chats/팀방/2026-11-18.md"),
    ([{"role": "user", "content": "11월 25일 주간회의 결정 사항 알려줘"},
      _a("세션 만료 2시간, 배포 12월 3일입니다 [1].", "2026-11-25 주간회의")],
     "그 회의 할 일 담당자는?", "회의/2026-11-25 주간회의.md"),
    ([{"role": "user", "content": "환불 API 타임아웃 원인이 뭐였지?"},
      _a("PG사 쪽 문제였습니다 [1].", "2026-11-25")],
     "그거 누가 말했어?", "chats/팀방/2026-11-25.md"),
    ([{"role": "user", "content": "디자인 리뷰 회의 내용 알려줘"},
      _a("결제 화면 시안과 다크 모드를 다뤘습니다 [1].", "2026-11-20 디자인 리뷰")],
     "거기서 또 뭐 정했어?", "회의/2026-11-20 디자인 리뷰.md"),
    ([{"role": "user", "content": "배포일 언제로 정했지?"},
      _a("12월 3일 수요일입니다 [1].", "2026-11-23")],
     "그날 다른 결정은 없었어?", "chats/팀방/2026-11-23.md"),
    # three-turn chain: the subject (결제 모듈/토스페이먼츠) is two turns back
    ([{"role": "user", "content": "결제 모듈 토스페이먼츠로 바꾸자고 누가 했지?"},
      _a("민수입니다 [1].", "2026-11-20"),
      {"role": "user", "content": "그 사람 그날 또 뭐라고 했어?"},
      _a("그 뒤로 지은이 정산 주기 얘기를 했습니다 [1].", "2026-11-20")],
     "그럼 회의에서는 최종적으로 어떻게 됐어?", "회의/2026-11-18 주간회의.md"),
    # topic switch: history must not drag the old subject in
    ([{"role": "user", "content": "배포일 언제로 정했지?"}, _a("12월 3일입니다 [1].", "2026-11-23")],
     "한강 러닝 기록 몇 분이었지?", "개인/운동 일지.md"),
]


def _ko_time(h: int, m: int) -> str:
    return f"{'오전' if h < 12 else '오후'} {h % 12 or 12}시 {m:02d}분"


def build_vault(v: Path) -> None:
    rnd = random.Random(11)
    start = date(2026, 11, 16)
    by_day: dict[int, list] = {}
    for off, hh, mm, who, text in FACTS:
        by_day.setdefault(off, []).append((hh, mm, who, text))
    for off in range(14):
        msgs = list(by_day.get(off, []))
        for _ in range(rnd.randint(30, 60)):
            msgs.append((rnd.randint(9, 22), rnd.randint(0, 59), rnd.choice(SPEAKERS),
                         rnd.choice(FILLER)))
        msgs.sort(key=lambda x: (x[0], x[1]))
        day = start + timedelta(days=off)
        paras, prev = [], None
        for hh, mm, who, text in msgs:
            t = hh * 60 + mm
            if prev is None or t - prev >= 30:
                paras.append(f"*— {_ko_time(hh, mm)} —*")
            prev = t
            paras.append(f"**{who}**: {text}")
        week = "월화수목금토일"[day.weekday()]
        body = f"# 팀방 · {day.isoformat()} ({week})\n\n" + "\n\n".join(paras) + "\n"
        fm = (f"---\nsource: kakaotalk\nroom: 팀방\nparticipants: [{', '.join(SPEAKERS)}]\n"
              f"date: {day.isoformat()}\nmessages: {len(msgs)}\ntags: [카카오톡]\n---\n\n")
        p = v / "chats" / "팀방" / f"{day.isoformat()}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(fm + body, encoding="utf-8", newline="\n")
    for rel, (d, sections) in MINUTES.items():
        title = Path(rel).stem
        txt = f"---\ndate: {d}\ntags: [회의록]\n---\n\n# {title}\n\n" + "\n\n".join(
            f"## {h}\n{b}" for h, b in sections) + "\n"
        p = v / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8", newline="\n")
    for rel, txt in DISTRACTORS.items():
        p = v / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt + "\n", encoding="utf-8", newline="\n")


def _fact_path(i: int) -> str:
    return f"chats/팀방/{(date(2026, 11, 16) + timedelta(days=FACTS[i][0])).isoformat()}.md"


def run(root: Path, tag: str, cfg_over: dict, k: int = 8) -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from lemory.config import LemoryConfig
    from lemory.engine import Engine

    v = root / "chatvault"
    if not v.exists():
        build_vault(v)
    cfg = LemoryConfig(vault=v, data_dir=root / f"idx-chat-{tag}", provider="local",
                       **cfg_over)
    eng = Engine(cfg)
    t0 = time.perf_counter()
    eng.index()
    idx_s = time.perf_counter() - t0
    lat: list[float] = []

    def view(q, history=None):
        t = time.perf_counter()
        out = eng.search_view(q, k=k, history=history)
        lat.append((time.perf_counter() - t) * 1000)
        return out

    for q, *_ in CHAT_QUERIES + MINUTES_QUERIES:  # warm
        view(q)
    lat.clear()
    res: dict = {"tag": tag, "cfg": cfg_over, "index_s": round(idx_s, 1), "chat": [],
                 "minutes": [], "multiturn": []}
    for q, fi, spk in CHAT_QUERIES:
        gold = _fact_path(fi)
        hits = view(q)["hits"]
        paths = [h["path"] for h in hits]
        rank = paths.index(gold) + 1 if gold in paths else 0
        g = hits[rank - 1] if rank else None
        res["chat"].append({"q": q, "rank": rank, "speaker_visible": bool(
            g and f"{spk}:" in g["snippet"].replace("", "").replace("", "")),
            "fact_in_snippet": bool(g and FACTS[fi][4][:6] in g["snippet"].replace(
                "", "").replace("", ""))})
    for q, gold, section, row in MINUTES_QUERIES:
        hits = view(q)["hits"]
        paths = [h["path"] for h in hits]
        rank = paths.index(gold) + 1 if gold in paths else 0
        top = hits[0] if hits else None
        res["minutes"].append({
            "q": q, "rank": rank,
            "section_at_1": bool(top and top["path"] == gold and section in (top["heading"] or "")),
            "row_at_1": bool(top and top["path"] == gold and row in top["snippet"].replace(
                "", "").replace("", "")),
            "top_heading": top["heading"] if top else None})
    for hist, q, gold in MULTITURN:
        with_h = [h["path"] for h in view(q, history=hist)["hits"]]
        without = [h["path"] for h in view(q)["hits"]]
        res["multiturn"].append({"q": q, "with_history": gold in with_h[:3],
                                 "without_history": gold in without[:3],
                                 "with_at1": with_h[:1] == [gold],
                                 "without_at1": without[:1] == [gold],
                                 "carried": eng.followup_query(q, hist)[1]})
    eng.close()

    def _agg(rows, key):
        return round(sum(1 for r in rows if r[key]) / max(1, len(rows)), 3)

    def _hit(rows, n):
        return round(sum(1 for r in rows if 0 < r["rank"] <= n) / max(1, len(rows)), 3)

    def _mrr(rows):
        return round(statistics.mean(1 / r["rank"] if r["rank"] else 0 for r in rows), 3)

    res["summary"] = {
        "chat_hit1": _hit(res["chat"], 1), "chat_hit5": _hit(res["chat"], 5),
        "chat_mrr": _mrr(res["chat"]), "chat_speaker_visible": _agg(res["chat"], "speaker_visible"),
        "chat_fact_in_snippet": _agg(res["chat"], "fact_in_snippet"),
        "minutes_hit1": _hit(res["minutes"], 1), "minutes_section1": _agg(res["minutes"], "section_at_1"),
        "minutes_row1": _agg(res["minutes"], "row_at_1"),
        "multiturn_hit3_with": _agg(res["multiturn"], "with_history"),
        "multiturn_hit3_without": _agg(res["multiturn"], "without_history"),
        "multiturn_hit1_with": _agg(res["multiturn"], "with_at1"),
        "multiturn_hit1_without": _agg(res["multiturn"], "without_at1"),
        "p50_ms": round(statistics.median(lat), 1),
    }
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--tag", default="base")
    ap.add_argument("--cfg", default="{}")
    a = ap.parse_args()
    root = Path(a.root)
    root.mkdir(parents=True, exist_ok=True)
    res = run(root, a.tag, json.loads(a.cfg))
    (root / f"res-chat-{a.tag}.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res["summary"], ensure_ascii=False))
    for part in ("chat", "minutes", "multiturn"):
        for r in res[part]:
            print(part, json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
