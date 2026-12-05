"""KakaoTalk chat export → one Markdown note per room per day.

Handles the export shapes KakaoTalk actually produces:

* Android ``.txt``  ``2024년 3월 5일 오후 2:14, 홍길동 : 내용`` with date header
  lines ``2024년 3월 5일 화요일``
* iOS ``.txt``      ``2024. 3. 5. 오후 2:14, 홍길동 : 내용`` (also 24-hour
  ``2024. 3. 5. 14:14, …`` and AM/PM variants)
* PC ``.txt``       ``--------------- 2024년 3월 5일 화요일 ---------------``
  then ``[홍길동] [오후 2:14] 내용``
* PC ``.csv``       ``Date,User,Message``

plus the header block (``… 님과 카카오톡 대화`` / ``저장한 날짜 : …``),
multi-line messages, system lines (입장/퇴장/초대/내보내기/삭제된 메시지 —
dropped), media placeholders (사진/동영상/이모티콘/파일 — kept as short
markers), 오전/오후 12-hour edge cases (오전 12시 = 00h, 오후 12시 = 12h), and
UTF-8 / UTF-8-BOM / UTF-16 / CP949 encodings.

Notes use the speaker layout the chat importer writes (``**이름**: 내용``
paragraphs), so the indexer's speaker-burst chunking applies. Re-importing
is idempotent: a day file that Lemory wrote and nobody edited is replaced
when the new export has at least as many messages; a day the user edited, or
a shorter (partial boundary) day, is left alone.
"""

from __future__ import annotations
from ..textio import read_text_any

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import yaml

IMPORT_ROOT = "가져옴/카카오톡"
_WEEK = "월화수목금토일"


class KakaoError(ValueError):
    status = 400


@dataclass
class Message:
    when: datetime
    speaker: str
    text: str


@dataclass
class Chat:
    room: str = ""
    saved_at: str = ""
    fmt: str = ""
    messages: list[Message] = field(default_factory=list)
    system_lines: int = 0


# ------------------------------------------------------------- decoding

def decode_bytes(data: bytes) -> str:
    """BOM → UTF-16 null-byte heuristic → strict UTF-8 → CP949."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace")
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le", "replace")
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be", "replace")
    sample = data[:4000]
    if len(sample) >= 4 and sample.count(0) > len(sample) // 5:
        odd = sum(1 for i in range(1, len(sample), 2) if sample[i] == 0)
        even = sum(1 for i in range(0, len(sample), 2) if sample[i] == 0)
        return data.decode("utf-16-le" if odd >= even else "utf-16-be", "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp949")
    except UnicodeDecodeError:
        return data.decode("utf-8", "replace")


# -------------------------------------------------------------- patterns
_DATE_KO = r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일"
_DATE_DOT = r"(\d{4})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?"
_AMPM = r"(오전|오후|AM|PM|am|pm|a\.m\.|p\.m\.)"
_TIME = rf"(?:{_AMPM}\s*)?(\d{{1,2}}):(\d{{2}})(?::\d{{2}})?(?:\s*{_AMPM})?"

# mobile (Android/iOS): "<date> [요일] <time>, <rest>"
_MOBILE = re.compile(
    rf"^\s*(?:{_DATE_KO}|{_DATE_DOT})\s*(?:[가-힣]요일\s*)?{_TIME}\s*,\s*(.*)$")
# date-only / date+time-without-comma header lines (day separators)
_MOBILE_DAY = re.compile(
    rf"^\s*(?:{_DATE_KO}|{_DATE_DOT})\s*(?:[가-힣]요일)?\s*(?:{_TIME})?\s*$")
_PC_DAY = re.compile(rf"^\s*-{{3,}}\s*{_DATE_KO}\s*(?:[가-힣]요일)?\s*-{{3,}}\s*$")
_PC_MSG = re.compile(rf"^\[([^\]\n]{{1,60}})\]\s*\[{_TIME}\]\s?(.*)$")
_HEADER_ROOM = re.compile(r"^\s*(.+?)\s*님과\s*카카오톡\s*대화\s*$")
_HEADER_ROOM2 = re.compile(r"^\s*(.+?)\s*카카오톡\s*대화\s*$")
_SAVED = re.compile(r"^\s*저장한\s*날짜\s*[:：]\s*(.+?)\s*$")

_SYSTEM = re.compile(
    r"(님이\s*(들어왔습니다|나갔습니다|입장했습니다|입장하셨습니다|퇴장했습니다|퇴장하셨습니다)"
    r"|님을\s*(초대했습니다|초대하였습니다|내보냈습니다)"
    r"|님이\s*.+님(과\s*.+님)?을\s*초대(했|하였)습니다"
    r"|님이\s*(방장|부방장)"
    r"|채팅방\s*관리자가"
    r"|메시지가\s*삭제되었습니다"
    r"|삭제된\s*메시지입니다"
    r"|운영정책을\s*위반한"
    r"|채팅방\s*(이름|사진)을\s*변경"
    r"|님이\s*채팅방을\s*나갔습니다"
    r")\.?\s*$")
_DELETED = re.compile(r"^(삭제된 메시지입니다\.?|메시지가 삭제되었습니다\.?|"
                      r"This message was deleted\.?)$")
_PLACEHOLDERS = [
    (re.compile(r"^사진(\s*\d+\s*장)?$"), lambda m: f"(사진{m.group(1) or ''})".replace("  ", " ")),
    (re.compile(r"^동영상$"), lambda m: "(동영상)"),
    (re.compile(r"^\(?이모티콘\)?$"), lambda m: "(이모티콘)"),
    (re.compile(r"^\(?스티커\)?$"), lambda m: "(스티커)"),
    (re.compile(r"^음성\s*메시지$"), lambda m: "(음성메시지)"),
    (re.compile(r"^파일\s*[:：]\s*(.+)$"), lambda m: f"(파일: {m.group(1).strip()})"),
    (re.compile(r"^(Photo|Video|Emoticon|Sticker)$", re.I), lambda m: f"({m.group(1)})"),
]


def _hour(h: int, ampm: str | None) -> int:
    a = (ampm or "").lower().replace(".", "")
    if a in ("오전", "am"):
        return 0 if h == 12 else h
    if a in ("오후", "pm"):
        return 12 if h == 12 else h + 12
    return h


def _dt(y, mo, d, ampm1, hh, mm, ampm2) -> datetime | None:
    try:
        return datetime(int(y), int(mo), int(d), _hour(int(hh), ampm1 or ampm2), int(mm))
    except ValueError:
        return None


def _mobile_parts(m: re.Match) -> tuple[datetime | None, str]:
    g = m.groups()
    y, mo, d = (g[0], g[1], g[2]) if g[0] else (g[3], g[4], g[5])
    return _dt(y, mo, d, g[6], g[7], g[8], g[9]), g[10]


def _clean_text(text: str) -> str | None:
    """Message body → kept text, short marker, or None (drop)."""
    t = text.strip()
    if not t:
        return None
    if _DELETED.match(t):
        return None
    for pat, fn in _PLACEHOLDERS:
        m = pat.match(t)
        if m:
            return fn(m)
    return text


# ------------------------------------------------------------------ parse

def _parse_csv(text: str, chat: Chat) -> None:
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    for row in reader:
        if len(row) < 3:
            continue
        when = _parse_any_datetime(row[0])
        if when is None:
            continue
        speaker = row[1].strip()
        body = ",".join(row[2:]) if len(row) > 3 else row[2]
        if not speaker:
            chat.system_lines += 1
            continue
        if _SYSTEM.search(body.strip()) and "\n" not in body.strip():
            chat.system_lines += 1
            continue
        chat.messages.append(Message(when, speaker, body))
    _ = header


def _parse_any_datetime(s: str) -> datetime | None:
    s = s.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S",
                "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    m = re.match(rf"^\s*(?:{_DATE_KO}|{_DATE_DOT})\s*(?:[가-힣]요일\s*)?{_TIME}\s*$", s)
    if m:
        g = m.groups()
        y, mo, d = (g[0], g[1], g[2]) if g[0] else (g[3], g[4], g[5])
        return _dt(y, mo, d, g[6], g[7], g[8], g[9])
    return None


def parse(data: "bytes | str") -> Chat:
    """Parse any supported KakaoTalk export into a Chat (messages in order)."""
    text = decode_bytes(data) if isinstance(data, (bytes, bytearray)) else data
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    chat = Chat()
    first = text.lstrip("﻿").split("\n", 1)[0].strip()
    if re.match(r"^\s*\"?Date\"?\s*,\s*\"?User\"?\s*,\s*\"?Message\"?", first, re.I):
        chat.fmt = "pc-csv"
        _parse_csv(text.lstrip("﻿"), chat)
        return chat

    cur_day: date | None = None
    last: Message | None = None
    head_lines = 0
    for raw in text.lstrip("﻿").split("\n"):
        line = raw.rstrip()
        head_lines += 1
        if head_lines <= 4 and not chat.messages:
            m = _HEADER_ROOM.match(line) or (
                _HEADER_ROOM2.match(line) if "카카오톡 대화" in line else None)
            if m and not chat.room:
                chat.room = m.group(1).strip()
                continue
            m = _SAVED.match(line)
            if m:
                chat.saved_at = m.group(1)
                continue
        m = _PC_DAY.match(line)
        if m:
            chat.fmt = chat.fmt or "pc-txt"
            try:
                cur_day = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                cur_day = None
            last = None
            continue
        m = _PC_MSG.match(line)
        if m and cur_day is not None:
            speaker, a1, hh, mm, a2, body = m.groups()
            try:
                when = datetime(cur_day.year, cur_day.month, cur_day.day,
                                _hour(int(hh), a1 or a2), int(mm))
            except ValueError:
                when = None
            if when is not None:
                chat.fmt = "pc-txt"
                last = Message(when, speaker.strip(), body)
                chat.messages.append(last)
                continue
        m = _MOBILE.match(line)
        if m:
            when, rest = _mobile_parts(m)
            if when is not None:
                if not chat.fmt:
                    chat.fmt = "android-txt" if "년" in line.split(",")[0] else "ios-txt"
                if " : " in rest:
                    speaker, body = rest.split(" : ", 1)
                    last = Message(when, speaker.strip(), body)
                    chat.messages.append(last)
                else:
                    chat.system_lines += 1  # join/leave/invite/kick lines
                    last = None
                continue
        if _MOBILE_DAY.match(line):
            last = None
            continue
        if _SYSTEM.search(line.strip()):
            chat.system_lines += 1
            last = None
            continue
        if last is not None:
            last.text += "\n" + line   # continuation of a multi-line message
    return chat


# ----------------------------------------------------------------- render
_SPEAKER_BAD = re.compile(r"[*:：\n\r\[\]#]+")


def _speaker(name: str) -> str:
    s = _SPEAKER_BAD.sub(" ", name).strip()
    s = re.sub(r"\s+", " ", s)
    return s[:24].strip() or "알 수 없음"


def _neutralize(line: str) -> str:
    """Message text must not turn into headings, tags, wikilinks or fences."""
    line = line.replace("[[", "\\[\\[").replace("]]", "\\]\\]")
    line = re.sub(r"(^|\s)#", lambda m: m.group(1) + "\\#", line)
    line = line.replace("```", "\\`\\`\\`")
    if re.match(r"^\s*(>|-{3,}\s*$|={3,}\s*$)", line):
        line = "\\" + line.lstrip()
    return line


def _ko_time(dt: datetime) -> str:
    h = dt.hour
    ampm = "오전" if h < 12 else "오후"
    h12 = h % 12 or 12
    return f"{ampm} {h12}시 {dt.minute:02d}분"


def render_day(room: str, day: date, msgs: list[Message], me: str = "") -> tuple[str, list[str], int]:
    """(body markdown, participants, kept message count) for one day."""
    paras: list[str] = []
    participants: list[str] = []
    prev: datetime | None = None
    kept = 0
    for msg in msgs:
        body = _clean_text(msg.text)
        if body is None:
            continue
        who = _speaker(msg.speaker)
        if who not in participants:
            participants.append(who)
        if prev is None or (msg.when - prev).total_seconds() >= 30 * 60:
            # time marker paragraph · no colon, so it can never be read as a
            # speaker line by the burst chunker
            paras.append(f"*— {_ko_time(msg.when)} —*")
        prev = msg.when
        lines = [ln for ln in body.split("\n")]
        # collapse blank lines inside a message: a blank line would split the
        # message into a speaker-less paragraph and break burst detection
        lines = [_neutralize(ln.rstrip()) for ln in lines if ln.strip()]
        shown = "나" if me and who == _speaker(me) else who
        paras.append(f"**{shown}**: " + "\n".join(lines))
        kept += 1
    heading = f"# {room} · {day.isoformat()} ({_WEEK[day.weekday()]})"
    return heading + "\n\n" + "\n\n".join(paras) + "\n", participants, kept


def _yaml_line(key: str, value) -> str:
    """Block-style top-level key; scalar lists inline (`tags: [a, b]`)."""
    if isinstance(value, list):
        return f"{key}: " + yaml.safe_dump(value, allow_unicode=True, default_flow_style=True,
                                           width=100000).strip() + "\n"
    return yaml.safe_dump({key: value}, allow_unicode=True, default_flow_style=False,
                          width=100000)


def _digest(body: str) -> str:
    return hashlib.sha1(body.strip().encode("utf-8")).hexdigest()[:16]


def _split_fm(raw: str) -> tuple[dict, str]:
    if raw.startswith("---"):
        end = raw.find("\n---", 3)
        if end != -1:
            try:
                fm = yaml.safe_load(raw[3:end])
            except yaml.YAMLError:
                fm = None
            if isinstance(fm, dict):
                nl = raw.find("\n", end + 1)
                return fm, (raw[nl + 1:] if nl != -1 else "").lstrip("\n")
    return {}, raw


_FOLDER_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f#^\[\]]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}


def room_folder_name(room: str) -> str:
    s = unicodedata.normalize("NFC", room or "")
    s = re.sub(r"\s+", " ", _FOLDER_BAD.sub(" ", s)).strip()[:60].strip().strip(". ")
    if not s:
        s = "카카오톡 대화"
    if s.split(".")[0].upper() in _RESERVED:
        s = "_" + s
    return s


def import_kakao(engine, data: bytes, room: str = "", me: str = "",
                 dry_run: bool = False, client: str = "", index=None) -> dict:
    chat = parse(data)
    if not chat.messages:
        raise KakaoError("카카오톡 대화 메시지를 찾지 못했습니다 · 카카오톡의 "
                         "'대화 내보내기' 파일(.txt/.csv)인지 확인해 주세요")
    room_name = (room or "").strip() or chat.room
    if room_name and not room:
        # Android group exports append the member count: "동창회 23 님과 …"
        room_name = re.sub(r"\s+\d{1,3}$", "", room_name).strip() or room_name
    room_name = room_name or "카카오톡 대화"
    folder = f"{IMPORT_ROOT}/{room_folder_name(room_name)}"
    vault = engine.cfg.resolved_vault()
    base = engine.safe_path(folder)

    by_day: dict[date, list[Message]] = {}
    for msg in chat.messages:
        by_day.setdefault(msg.when.date(), []).append(msg)

    notes, written, all_people = [], [], []
    skipped = unchanged = 0
    total = 0
    # a re-import without --me keeps the "나" the first import chose (read
    # from any earlier day note of this room) instead of rewriting every day
    if not me and base.is_dir():
        for prev in sorted(base.glob("*.md")):
            try:
                pfm, _ = _split_fm(read_text_any(prev))
            except OSError:
                continue
            if str(pfm.get("source", "")) == "kakaotalk" and pfm.get("me"):
                me = str(pfm["me"])
                break
    for day in sorted(by_day):
        body, people, kept = render_day(room_name, day, by_day[day], me=me)
        if not kept:
            continue
        total += kept
        for p in people:
            if p not in all_people:
                all_people.append(p)
        rel = f"{folder}/{day.isoformat()}.md"
        notes.append({"path": rel, "date": day.isoformat(), "messages": kept})
        if dry_run:
            continue
        digest = _digest(body)
        fm = {"source": "kakaotalk", "room": room_name, "participants": people,
              "date": day, "messages": kept}
        if me:
            fm["me"] = me
        fm.update({"tags": ["카카오톡"], "lemory_generated": True,
                   "kakao_digest": digest})
        text = "---\n" + "".join(_yaml_line(k, v) for k, v in fm.items()) + "---\n\n" + body
        target = base / f"{day.isoformat()}.md"
        if target.exists():
            old_fm, old_body = _split_fm(read_text_any(target))
            if str(old_fm.get("source", "")) != "kakaotalk":
                skipped += 1      # someone else's note at our path: never touch
                continue
            if str(old_fm.get("kakao_digest", "")) != _digest(old_body):
                skipped += 1      # the user edited this day: keep their version
                continue
            if old_fm.get("kakao_digest") == digest:
                unchanged += 1
                continue
            try:
                old_n = int(old_fm.get("messages") or 0)
            except (TypeError, ValueError):
                old_n = 0
            if kept < old_n:
                unchanged += 1    # partial boundary day from a shorter export
                continue
            target.write_text(text, encoding="utf-8", newline="\n")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with open(target, "x", encoding="utf-8", newline="\n") as fh:
                    fh.write(text)
            except FileExistsError:
                skipped += 1
                continue
        written.append(target.relative_to(vault).as_posix())

    if written:
        (index or (lambda ps: engine.index(paths=ps, embed_wait=0)))(set(written))
    if not dry_run and getattr(engine.cfg, "event_log", False):
        engine.store.log_event("import", client=client or "import", path=folder,
                               detail={"kind": "kakaotalk", "room": room_name,
                                       "written": len(written), "messages": total})
    days = [n["date"] for n in notes]
    return {
        "room": room_name, "participants": all_people, "messages": total,
        "days": len(notes), "date_from": days[0] if days else None,
        "date_to": days[-1] if days else None, "notes": notes,
        "written": len(written), "dry_run": bool(dry_run),
        "skipped": skipped, "unchanged": unchanged, "format": chat.fmt,
        "folder": folder,
    }


def import_kakao_file(engine, path: Path, **kw) -> dict:
    return import_kakao(engine, Path(path).read_bytes(), **kw)
