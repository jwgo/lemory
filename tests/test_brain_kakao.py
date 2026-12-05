"""KakaoTalk export importer: every real export shape, encodings, system
lines, 12-hour edge cases, idempotent re-import. Synthetic names only."""
from __future__ import annotations

from datetime import datetime

import pytest

from lemory.ingestion import kakao
from lemory.ingestion.markdown import _is_chat_section, render_plain

ANDROID = """테스트방 님과 카카오톡 대화
저장한 날짜 : 2024년 3월 10일 오후 3:22


2024년 3월 5일 화요일
2024년 3월 5일 오전 12:05, 김가상 : 자정 넘었다
2024년 3월 5일 오후 12:30, 이샘플 : 점심 뭐 먹지
2024년 3월 5일 오후 2:14, 김가상 : 회의록 정리했어
두 번째 줄
#태그아님 [[링크아님]]
2024년 3월 5일 오후 2:15, 박예시님이 들어왔습니다.
2024년 3월 5일 오후 2:16, 이샘플 : 사진
2024년 3월 5일 오후 2:17, 이샘플 : 삭제된 메시지입니다.
2024년 3월 5일 오후 2:18, 박예시 : 이모티콘
2024년 3월 6일 수요일
2024년 3월 6일 오전 9:01, 김가상 : 좋은 아침
"""

IOS = """테스트방 님과 카카오톡 대화
저장한 날짜 : 2024. 3. 10. 오후 3:22

2024년 3월 5일 화요일
2024. 3. 5. 오전 12:05, 김가상 : 자정 넘었다
2024. 3. 5. 오후 12:30, 이샘플 : 점심 뭐 먹지
2024. 3. 5. 14:14, 김가상 : 이십사시간 표기
여러 줄 메시지
2024. 3. 5. 오후 2:20: 이샘플님이 나갔습니다.
"""

PC = """테스트방 님과 카카오톡 대화
저장한 날짜 : 2024-03-10 15:22:11

--------------- 2024년 3월 5일 화요일 ---------------
[김가상] [오전 12:05] 자정 넘었다
[이샘플] [오후 12:30] 점심 뭐 먹지
이어지는 줄
박예시님이 들어왔습니다.
[박예시] [오후 2:16] 파일: 보고서.pdf
--------------- 2024년 3월 6일 수요일 ---------------
[김가상] [오전 9:01] 좋은 아침
"""

CSV = """Date,User,Message
2024-03-05 00:05:00,"김가상","자정 넘었다"
2024-03-05 12:30:00,"이샘플","점심, 뭐 먹지
두 줄"
2024-03-06 09:01:00,"김가상","좋은 아침"
"""


def test_android_parse_edge_cases():
    chat = kakao.parse(ANDROID.encode("utf-8"))
    assert chat.room == "테스트방" and chat.fmt == "android-txt"
    when = [m.when for m in chat.messages]
    assert when[0] == datetime(2024, 3, 5, 0, 5)     # 오전 12시 = 00h
    assert when[1] == datetime(2024, 3, 5, 12, 30)   # 오후 12시 = 12h
    assert when[2] == datetime(2024, 3, 5, 14, 14)
    assert chat.messages[2].text.splitlines() == ["회의록 정리했어", "두 번째 줄",
                                                  "#태그아님 [[링크아님]]"]
    assert chat.system_lines == 1
    assert [m.speaker for m in chat.messages][-1] == "김가상"


def test_ios_and_pc_and_csv_parse():
    ios = kakao.parse(IOS.encode("utf-8"))
    assert ios.fmt == "ios-txt" and len(ios.messages) == 3
    assert ios.messages[0].when.hour == 0 and ios.messages[2].when.hour == 14
    assert "여러 줄 메시지" in ios.messages[2].text

    pc = kakao.parse(PC.encode("utf-8"))
    assert pc.fmt == "pc-txt" and pc.room == "테스트방"
    assert [m.when.hour for m in pc.messages] == [0, 12, 14, 9]
    assert pc.messages[1].text == "점심 뭐 먹지\n이어지는 줄"
    assert pc.system_lines == 1

    csv = kakao.parse(CSV.encode("utf-8-sig"))
    assert csv.fmt == "pc-csv" and len(csv.messages) == 3
    assert csv.messages[1].text == "점심, 뭐 먹지\n두 줄"


@pytest.mark.parametrize("enc", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "cp949"])
def test_encodings(enc):
    chat = kakao.parse(ANDROID.encode(enc))
    assert chat.room == "테스트방" and len(chat.messages) == 7


def test_render_is_chat_layout_and_neutralized():
    chat = kakao.parse(ANDROID.encode("utf-8"))
    day = [m for m in chat.messages if m.when.day == 5]
    body, people, kept = kakao.render_day("테스트방", day[0].when.date(), day, me="김가상")
    assert kept == 5 and people == ["김가상", "이샘플", "박예시"]  # deleted msg dropped
    assert "**나**: 자정 넘었다" in body and "**이샘플**: (사진)" in body
    assert "(이모티콘)" in body and "삭제된" not in body
    assert "\\#태그아님" in body and "\\[\\[링크아님" in body
    paras = [p for p in render_plain(body.split("\n", 1)[1]).split("\n\n") if p.strip()]
    assert _is_chat_section(paras)      # burst chunking applies
    # time markers can never be mistaken for speakers
    assert "*— 오전 12시 05분 —*" in body


def test_import_writes_day_notes_and_is_idempotent(engine):
    engine.index()
    rep = engine.import_kakao(ANDROID.encode("utf-8"), me="김가상", client="test")
    assert rep["room"] == "테스트방" and rep["days"] == 2 and rep["written"] == 2
    assert rep["date_from"] == "2024-03-05" and rep["date_to"] == "2024-03-06"
    assert rep["messages"] == 6 and set(rep["participants"]) == {"김가상", "이샘플", "박예시"}
    p = "가져옴/카카오톡/테스트방/2024-03-05.md"
    assert rep["notes"][0] == {"path": p, "date": "2024-03-05", "messages": 5}
    raw = engine.read_note(p)
    assert raw.startswith("---\nsource: kakaotalk\nroom: 테스트방\n")
    assert "date: 2024-03-05" in raw and "lemory_generated: true" in raw
    assert any(h.path == p for h in engine.search("회의록 정리", k=5))

    again = engine.import_kakao(ANDROID.encode("utf-8"), me="김가상")
    assert again["written"] == 0 and again["unchanged"] == 2
    # forgetting --me on a re-import keeps the earlier "나" (no rewrite)
    no_me = engine.import_kakao(ANDROID.encode("utf-8"))
    assert no_me["written"] == 0 and no_me["unchanged"] == 2
    # a shorter export (partial boundary day) never shrinks a day
    short = "\n".join(ANDROID.splitlines()[:6]) + "\n"
    rep2 = engine.import_kakao(short.encode("utf-8"), me="김가상")
    assert rep2["written"] == 0 and "회의록 정리했어" in engine.read_note(p)
    # a day the user edited is left alone
    target = engine.safe_path(p)
    target.write_text(target.read_text(encoding="utf-8") + "\n내 메모\n", encoding="utf-8")
    longer = ANDROID + "2024년 3월 5일 오후 11:59, 이샘플 : 마지막\n"
    rep3 = engine.import_kakao(longer.encode("utf-8"), me="김가상")
    assert rep3["skipped"] == 1 and "내 메모" in engine.read_note(p)

    dry = engine.import_kakao(PC.encode("utf-8"), room="다른 방", dry_run=True)
    assert dry["dry_run"] and dry["written"] == 0 and dry["notes"]
    assert not engine.safe_path("가져옴/카카오톡/다른 방").exists()


def test_room_name_sanitized_and_member_count_stripped(engine):
    engine.index()
    data = ANDROID.replace("테스트방 님과", "동창:모임? 23 님과").encode("utf-8")
    rep = engine.import_kakao(data)
    assert rep["room"] == "동창:모임?"
    assert rep["notes"][0]["path"].startswith("가져옴/카카오톡/동창 모임/")
    with pytest.raises(ValueError):
        engine.import_kakao("그냥 텍스트\n".encode("utf-8"))


def test_http_import_kakao(client):
    r = client.post("/api/import/kakao", params={"me": "김가상"},
                    content=ANDROID.encode("utf-16"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert {"room", "participants", "messages", "days", "date_from", "date_to",
            "notes", "written", "dry_run"} <= set(body)
    assert body["written"] == 2
    assert client.post("/api/import/kakao", content=b"").status_code == 400
    assert client.post("/api/import/kakao", content="아무 내용".encode()).status_code == 400
