"""Second-brain HTTP surface: every endpoint returns the contract shape on an
empty vault and on a populated one; console static serving; CSRF; body caps."""
from __future__ import annotations

import datetime as dt
import time

import pytest
from fastapi.testclient import TestClient

from lemory.config import LemoryConfig
from lemory.engine import Engine
from lemory.interfaces import http as http_mod
from lemory.interfaces.http import build_app

TYPES = {"fact", "decision", "error", "preference", "procedure", "relation",
         "episode", "belief"}


@pytest.fixture
def empty_engine(tmp_path, fakes):
    dim, Fake = fakes
    v = tmp_path / "empty vault 한글"
    v.mkdir()
    eng = Engine(LemoryConfig(vault=v, data_dir=tmp_path / "edata", embed_dim=dim,
                              gemini_api_key="test"), llm=Fake())
    yield eng
    eng.close()


@pytest.fixture
def empty_client(empty_engine):
    with TestClient(build_app(empty_engine, watch=False), base_url="http://127.0.0.1") as c:
        yield c


@pytest.fixture
def rich_engine(engine, vault):
    (vault / "일지").mkdir()
    (vault / "법").mkdir()
    (vault / "법" / "전세 보증금.md").write_text(
        "---\ntags: [법, 전세]\n---\n# 전세 보증금\n\n전세 보증금 반환은 임대차 종료 시점이다. "
        "보증보험 가입을 확인하자.\n\n- [ ] 보증보험 서류 제출\n- [x] 계약서 사본\n", encoding="utf-8")
    (vault / "법" / "임대차 보호법.md").write_text(
        "---\ntags: [법, 전세]\n---\n# 임대차 보호법\n\n[[전세 보증금]] 반환 청구와 대항력. "
        "전세 보증금 보호를 위한 확정일자.\n", encoding="utf-8")
    (vault / "메모.md").write_text("전세 보증금 이야기를 메모한다. 전세 보증금은 중요하다.\n",
                                   encoding="utf-8")
    engine.index()
    engine.remember("배포 포트는 15000이다", type="fact", title="배포 포트", client="claude-code")
    engine.remember("빌드가 깨졌다 · 캐시 문제", type="error", title="빌드 실패", case="배포")
    engine.remember("다크 모드를 선호한다", type="preference", title="다크 모드")
    engine.remember("팀은 다음 분기 확장을 할 것 같다", type="belief", title="확장 전망",
                    confidence=0.6)
    engine.remember("팀이 확장을 확정했다", type="belief", title="확장 전망", confidence=0.9)
    return engine


@pytest.fixture
def rich_client(rich_engine):
    with TestClient(build_app(rich_engine, watch=False), base_url="http://127.0.0.1") as c:
        yield c


# ------------------------------------------------------------------ shapes

def _today_shape(t):
    assert set(t) >= {"date", "weekday", "daily", "briefing"}
    assert set(t["daily"]) == {"path", "exists", "content", "mtime"}
    b = t["briefing"]
    assert set(b) >= {"open_loops", "on_this_day", "resurfaced", "recent_ai_writes",
                      "counts", "stats"}
    assert set(b["counts"]) == {"pending", "inbox", "review_due", "conflicts"}
    assert set(b["stats"]) == {"documents", "chunks", "links", "last_sync"}
    assert isinstance(b["stats"]["last_sync"], float)


@pytest.mark.parametrize("which", ["empty", "rich"])
def test_every_endpoint_has_contract_shape(which, request):
    c = request.getfixturevalue(f"{which}_client")
    s = c.get("/api/system").json()
    assert {"version", "python", "platform", "vault", "vault_name", "provider",
            "llm_model", "embed_model", "embed_dim", "features", "folders",
            "onboarding"} <= set(s)
    assert set(s["features"]) == {"llm", "kiwi", "reranker", "stt", "tts", "hwp", "mcp_http"}
    assert all(isinstance(v, bool) for v in s["features"].values())
    today_name = dt.date.today().strftime("%Y-%m-%d")
    assert s["folders"] == {"daily": "일지", "daily_format": "%Y-%m-%d",
                            "daily_today": f"일지/{today_name}.md",
                            "inbox": "받은함", "memories": "memories"}
    # a display path: OS-native (backslashes on Windows), vault-relative stay POSIX
    import os

    assert os.path.isabs(s["vault"])
    if os.name == "nt":
        assert "\\" in s["vault"] and "/" not in s["vault"]
    assert "llm_provider" in s
    ob = s["onboarding"]
    assert set(ob) >= {"vault_ok", "vault_empty", "indexed_once", "embeddings",
                       "embeddings_detail", "llm", "llm_hint"}
    assert ob["vault_ok"] is True and ob["vault_empty"] is (which == "empty")
    assert ob["indexed_once"] is True   # sync startup index in tests

    _today_shape(c.get("/api/today").json())
    _today_shape(c.get("/api/today", params={"date": "2025-01-31"}).json())
    assert c.get("/api/today", params={"date": "어제"}).status_code == 400

    inbox = c.get("/api/inbox").json()
    assert inbox["folder"] == "받은함" and isinstance(inbox["items"], list)

    rv = c.get("/api/review").json()
    assert set(rv) == {"counts", "approvals", "conflicts", "drift", "recall"}
    assert set(rv["counts"]) == {"approvals", "conflicts", "broken_links", "recall"}
    assert rv["conflicts"] == c.get("/api/conflicts", params={"limit": 20}).json()
    assert rv["drift"] == c.get("/api/drift").json()
    assert rv["approvals"] == c.get("/api/pending").json()

    m = c.get("/api/memories").json()
    assert set(m) == {"total", "types", "items"} and set(m["types"]) == TYPES

    g = c.get("/api/graph").json()
    assert set(g) == {"nodes", "edges", "truncated", "total_docs"}

    p = c.get("/api/index/progress").json()
    assert set(p) >= {"state", "phase", "done", "total", "percent", "eta_seconds",
                      "started_at", "finished_at", "message", "error", "first_run"}
    assert p["state"] == "idle" and p["first_run"] is False

    assert c.get("/api/memory", params={"path": "없음.md"}).status_code == 404
    assert c.get("/api/mentions", params={"path": "없음.md"}).status_code == 404
    assert c.get("/api/note_view", params={"path": "없음.md"}).status_code == 404
    unknown = c.get("/api/graph", params={"focus": "없음.md"})
    assert unknown.status_code == 200
    assert unknown.json() == {"nodes": [], "edges": [], "truncated": False,
                              "total_docs": unknown.json()["total_docs"], "focus_found": False}
    assert c.get("/api/graph", params={"focus": "../밖.md"}).status_code == 400
    assert c.get("/api/memory", params={"path": "../밖.md"}).status_code == 400


def test_today_open_creates_daily_note(empty_client, empty_engine):
    r = empty_client.post("/api/today/open", json={"date": "2026-12-04"})
    assert r.status_code == 200
    body = r.json()
    assert body == {"path": "일지/2026-12-04.md", "created": True, "mtime": body["mtime"]}
    text = empty_engine.safe_path(body["path"]).read_text(encoding="utf-8")
    assert "## 오늘 할 일" in text and "## 메모" in text and "## 회고" in text
    again = empty_client.post("/api/today/open", json={"date": "2026-12-04"}).json()
    assert again["created"] is False
    t = empty_client.get("/api/today", params={"date": "2026-12-04"}).json()
    assert t["weekday"] == "금" and t["daily"]["exists"] and "회고" in t["daily"]["content"]
    # no body at all → today
    assert empty_client.post("/api/today/open").status_code == 200


def test_today_briefing_is_useful(rich_client, rich_engine, vault):
    t = rich_client.get("/api/today").json()
    loops = t["briefing"]["open_loops"]
    assert any(l["kind"] == "task" and l["text"] == "보증보험 서류 제출" for l in loops)
    assert not any(l["text"] == "계약서 사본" for l in loops)
    assert any(l["kind"] == "error" and l["title"] == "빌드 실패" for l in loops)
    writes = t["briefing"]["recent_ai_writes"]
    assert any(w["client"] == "claude-code" and w["title"] == "배포 포트" for w in writes)
    assert t["briefing"]["stats"]["documents"] >= 8


def test_on_this_day_and_resurfaced(engine, vault):
    import os

    day = dt.date(2026, 12, 4)
    (vault / "일지").mkdir()
    (vault / "일지" / "2025-12-04.md").write_text("작년 오늘의 기록\n", encoding="utf-8")
    (vault / "일지" / "2026-11-27.md").write_text("지난주 기록\n", encoding="utf-8")
    (vault / "일지" / "2026-11-04.md").write_text("지난달 기록\n", encoding="utf-8")
    (vault / "옛 노트.md").write_text("---\ndate: 2023-12-04\n---\n삼 년 전\n", encoding="utf-8")
    old = time.mktime((2026, 6, 1, 12, 0, 0, 0, 0, -1))
    for name in ("Dana Petrov.md", "Projects/Atlas Notes.md"):
        os.utime(vault / name, (old, old))
    recent = time.mktime((2026, 12, 2, 12, 0, 0, 0, 0, -1))
    os.utime(vault / "Mercury Initiative.md", (recent, recent))
    engine.index()
    engine.now = lambda: time.mktime((2026, 12, 4, 9, 0, 0, 0, 0, -1))
    t = engine.today("2026-12-04")
    labels = {r["path"]: r["label"] for r in t["briefing"]["on_this_day"]}
    assert labels["일지/2025-12-04.md"] == "1년 전"
    assert labels["일지/2026-11-27.md"] == "1주 전"
    assert labels["일지/2026-11-04.md"] == "1달 전"
    assert labels["옛 노트.md"] == "3년 전"
    res = t["briefing"]["resurfaced"]
    assert res and res[0]["path"] == "Dana Petrov.md"
    assert "Mercury Initiative" in res[0]["reason"] and res[0]["last_seen_days"] >= 100
    # deterministic for the day
    assert engine.today("2026-12-04")["briefing"]["resurfaced"] == res
    _ = day


# ----------------------------------------------------------- capture/inbox

def test_capture_file_discard_roundtrip(rich_client, rich_engine):
    r = rich_client.post("/api/capture", json={
        "text": "전세 보증금 반환 소송 준비: 내용증명 먼저", "tags": ["#할일"]})
    assert r.status_code == 200, r.text
    cap = r.json()
    assert cap["path"].startswith("받은함/") and cap["fetched"] is False
    assert set(cap["suggest"]) == {"folder", "tags", "links", "duplicates"}
    assert cap["suggest"]["folder"] == "법"
    assert "전세" in cap["suggest"]["tags"]
    raw = rich_engine.read_note(cap["path"])
    assert "status: inbox" in raw and "captured_at:" in raw and "source: quick" in raw

    items = rich_client.get("/api/inbox").json()["items"]
    it = next(i for i in items if i["path"] == cap["path"])
    assert it["source"] == "quick" and it["url"] is None and it["chars"] > 0
    assert isinstance(it["captured_at"], float)

    r = rich_client.post("/api/inbox/file", json={
        "path": cap["path"], "folder": "법", "title": "소송 준비",
        "tags": ["전세"], "links": ["법/전세 보증금.md"]})
    assert r.status_code == 200, r.text
    new = r.json()["path"]
    assert new == "법/소송 준비.md"
    text = rich_engine.read_note(new)
    assert "status: inbox" not in text and "lemory_generated" not in text
    assert "## 관련" in text and "[[전세 보증금]]" in text
    assert "할일" in text and "전세" in text
    assert not rich_engine.safe_path(cap["path"]).exists()

    # filing onto an existing name → 409; non-inbox source → 400
    cap2 = rich_client.post("/api/capture", json={"text": "또 하나"}).json()
    r = rich_client.post("/api/inbox/file", json={"path": cap2["path"], "folder": "법",
                                                  "title": "소송 준비"})
    assert r.status_code == 409
    assert rich_client.post("/api/inbox/file", json={"path": "메모.md", "folder": "법"}
                            ).status_code == 400
    r = rich_client.post("/api/inbox/discard", json={"path": cap2["path"]})
    assert r.status_code == 200 and r.json()["moved_to"].startswith(".trash/")
    assert rich_client.post("/api/capture", json={}).status_code == 400
    assert rich_client.post("/api/capture", json={"url": "ftp://x"}).status_code == 400


def test_capture_url_saves_bookmark_on_fetch_failure(empty_client, empty_engine, monkeypatch):
    from lemory.ingestion import webclip

    def boom(url, **kw):
        raise webclip.ClipError("내부망/로컬 주소는 가져오지 않습니다")

    monkeypatch.setattr(webclip, "clip_url", boom)
    r = empty_client.post("/api/capture", json={"url": "http://10.0.0.1/a"}).json()
    assert r["fetched"] is False and "error" in r
    raw = empty_engine.read_note(r["path"])
    assert "fetched: false" in raw and "url: http://10.0.0.1/a" in raw


def test_capture_url_fetches_and_detects_duplicate(empty_client, empty_engine, monkeypatch):
    from lemory.ingestion import webclip

    monkeypatch.setattr(webclip, "clip_url", lambda url, **kw: webclip.Clip(
        url=url, title="좋은 글: 제목", markdown="# 본문\n\n내용 문단입니다.", site="블로그"))
    a = empty_client.post("/api/capture", json={"url": "https://example.com/p"}).json()
    assert a["fetched"] is True and a["title"] == "좋은 글 제목"
    b = empty_client.post("/api/capture", json={"url": "https://example.com/p"}).json()
    assert b["path"] != a["path"]
    assert any(d["path"] == a["path"] for d in b["suggest"]["duplicates"])


# ----------------------------------------------------------------- review

def test_review_track_grade(rich_client, rich_engine):
    r = rich_client.post("/api/review/track", json={"path": "메모.md", "on": True})
    assert r.json() == {"path": "메모.md", "tracked": True}
    rv = rich_client.get("/api/review").json()
    card = next(c for c in rv["recall"] if c["path"] == "메모.md")
    assert card["kind"] == "note" and card["reps"] == 0
    assert set(card) == {"path", "title", "kind", "type", "snippet", "due",
                         "interval_days", "reps"}
    g = rich_client.post("/api/review/grade", json={"path": "메모.md", "grade": "good"}).json()
    assert g["interval_days"] == 1.0 and g["due"] > time.time() + 80000
    assert not any(c["path"] == "메모.md" for c in rich_client.get("/api/review").json()["recall"])
    assert rich_client.post("/api/review/grade", json={"path": "메모.md", "grade": "x"}
                            ).status_code == 400
    ev = rich_client.get("/api/events", params={"kinds": "review"}).json()
    assert any(e["detail"].get("grade") == "good" for e in ev)
    # auto-enrolled facts become due a day later
    rich_engine.now = lambda: time.time() + 2 * 86400
    due = {c["path"] for c in rich_engine.review()["recall"]}
    assert "memories/배포 포트.md" in due
    assert rich_client.post("/api/review/track", json={"path": "memories/배포 포트.md",
                                                       "on": False}).status_code == 200
    assert "memories/배포 포트.md" not in {c["path"] for c in rich_engine.review()["recall"]}


def test_note_carries_review_tracking(rich_client, rich_engine):
    def state(p):
        d = rich_client.get("/api/note", params={"path": p}).json()
        return d["tracked"], d["due"]

    assert state("메모.md") == (False, None)
    rich_client.post("/api/review/track", json={"path": "메모.md", "on": True})
    on, due = state("메모.md")
    assert on is True and isinstance(due, float)
    rich_client.post("/api/review/track", json={"path": "메모.md", "on": False})
    assert state("메모.md") == (False, None)
    # an auto-enrolled fact is tracked (due once its card exists); muting wins
    rich_engine.review()
    on, due = state("memories/배포 포트.md")
    assert on is True and due > time.time()
    rich_client.post("/api/review/track", json={"path": "memories/배포 포트.md", "on": False})
    assert state("memories/배포 포트.md") == (False, None)
    assert rich_client.get("/api/note", params={"path": "없음.md"}).status_code == 404


def test_recent_ai_writes_kind_and_undo(rich_client, rich_engine, vault):
    rich_engine.remember("팀이 확장을 보류했다", type="belief", title="확장 전망",
                         confidence=0.95, client="claude-code")
    rich_engine.append_note("메모.md", "AI가 덧붙인 줄", client="claude-code")
    rich_engine.remember("사람이 고칠 사실", type="fact", title="고칠 사실", client="claude-code")
    edited = vault / "memories" / "고칠 사실.md"
    raw = edited.read_text(encoding="utf-8")
    import os

    st = edited.stat()
    edited.write_text(raw.replace("lemory_generated: true", "lemory_generated: false"),
                      encoding="utf-8")
    os.utime(edited, (st.st_atime, st.st_mtime + 60))
    writes = rich_client.get("/api/today").json()["briefing"]["recent_ai_writes"]
    for w in writes:
        assert set(w) == {"path", "title", "client", "ts", "kind", "undo"}
        assert w["kind"] in {"memory", "append", "import", "capture"}
        assert w["undo"] in {"trash", "none"}
    by = {w["path"]: w for w in writes}
    assert by["memories/배포 포트.md"]["kind"] == "memory"
    assert by["memories/배포 포트.md"]["undo"] == "trash"
    # appended to a human note → never a whole-note trash
    assert by["메모.md"]["kind"] == "append" and by["메모.md"]["undo"] == "none"
    # a person edited the AI note afterwards → not offered for trash
    assert by["memories/고칠 사실.md"]["undo"] == "none"
    # a belief revision rewrote an existing note → none
    rev = [w for w in writes if w["title"] == "확장 전망"]
    assert rev and rev[0]["undo"] == "none"
    # an agent's capture is listed as `capture` (console captures are the
    # person's own and stay out of "AI writes")
    cap = rich_engine.capture(text="에이전트가 담은 메모", client="claude-code")
    rich_engine.capture(text="내가 담은 메모", client="console")
    writes = rich_client.get("/api/today").json()["briefing"]["recent_ai_writes"]
    mine = [w for w in writes if w["path"] == cap["path"]]
    assert mine and mine[0]["kind"] == "capture"
    assert not any("내가 담은" in w["title"] for w in writes)


def test_llm_hint_names_next_step(empty_engine, monkeypatch):
    import sys

    from lemory.brain.system import llm_hint

    h = llm_hint(empty_engine.cfg)
    assert h.startswith("답변을 켜려면 ANTHROPIC_API_KEY(또는 GEMINI_API_KEY·OPENAI_API_KEY)")
    assert "설정 ›" not in h   # the console has no key field; name the env var + file
    monkeypatch.setattr(sys, "platform", "win32")
    win = llm_hint(empty_engine.cfg)
    assert r"%USERPROFILE%\.lemory\env" in win
    assert "Ollama" in win and "openai_base_url" in win and "lemory[llama]" not in win
    monkeypatch.setattr(sys, "platform", "linux")
    assert "lemory[llama]" in llm_hint(empty_engine.cfg)


# ------------------------------------------------------- memory inspector

def test_memories_and_detail(rich_client):
    m = rich_client.get("/api/memories").json()
    assert m["types"]["fact"] == 1 and m["types"]["belief"] == 1 and m["types"]["error"] == 1
    fact = next(i for i in m["items"] if i["title"] == "배포 포트")
    assert fact["client"] == "claude-code" and fact["type"] == "fact"
    belief = next(i for i in m["items"] if i["type"] == "belief")
    assert belief["revisions"] == 2 and belief["confidence"] == 0.9
    only = rich_client.get("/api/memories", params={"type": "error"}).json()
    assert only["total"] == 1 and only["items"][0]["status"] == "open"
    q = rich_client.get("/api/memories", params={"q": "배포 포트"}).json()
    assert q["items"] and q["items"][0]["title"] == "배포 포트"
    by_client = rich_client.get("/api/memories", params={"client": "claude-code"}).json()
    assert by_client["total"] == 1
    page = rich_client.get("/api/memories", params={"limit": 1, "offset": 1}).json()
    assert len(page["items"]) == 1 and page["total"] == m["total"]

    d = rich_client.get("/api/memory", params={"path": belief["path"]}).json()
    assert d["type"] == "belief" and d["revisions"]
    assert "확장을 할 것 같다" in d["revisions"][0]["text"]
    assert set(d["provenance"]) == {"client", "session", "sources"}
    assert isinstance(d["frontmatter"], dict) and "## 변천" in d["body"]
    assert rich_client.get("/api/memory", params={"path": "메모.md"}).status_code == 404


# ------------------------------------------------- graph / mentions / view

def test_graph_mentions_note_view(rich_client):
    g = rich_client.get("/api/graph").json()
    titles = {n["title"]: n for n in g["nodes"]}
    assert titles["배포 포트"]["kind"] == "memory"
    assert {"id", "path", "title", "folder", "deg", "tags", "kind"} == set(titles["Dana Petrov"])
    assert g["edges"] and {"s", "t", "kind", "w"} == set(g["edges"][0])
    ego = rich_client.get("/api/graph", params={"focus": "Dana Petrov.md"}).json()
    assert {n["path"] for n in ego["nodes"]} >= {"Dana Petrov.md", "Mercury Initiative.md"}
    assert ego["focus_found"] is True and "focus_found" not in g
    small = rich_client.get("/api/graph", params={"limit": 2}).json()
    assert len(small["nodes"]) == 2 and small["truncated"] is True

    m = rich_client.get("/api/mentions", params={"path": "법/전세 보증금.md"}).json()
    back = {b["path"]: b for b in m["backlinks"]}
    assert "법/임대차 보호법.md" in back
    snip = back["법/임대차 보호법.md"]["snippets"][0]
    assert "\ue000전세 보증금\ue001" in snip
    un = {u["path"]: u for u in m["unlinked"]}
    assert "메모.md" in un and "\ue000" in un["메모.md"]["snippets"][0]
    assert len(un["메모.md"]["snippets"]) <= 3

    v = rich_client.get("/api/note_view", params={"path": "법/전세 보증금.md"}).json()
    assert v["levels"]["abstract"]["text"].startswith("전세 보증금")
    assert v["levels"]["full"]["tokens"] > v["levels"]["abstract"]["tokens"] > 0
    assert "text" in v["levels"]["overview"]


# ----------------------------------------------------- console static/CSRF

@pytest.fixture
def fake_console(tmp_path, monkeypatch):
    d = tmp_path / "console"
    (d / "dist" / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<html>legacy 콘솔</html>", encoding="utf-8")
    (d / "app.js").write_text("console.log('legacy')", encoding="utf-8")
    (d / "app.css").write_text("body{}", encoding="utf-8")
    monkeypatch.setattr(http_mod, "console_dir", lambda: d)
    return d


def test_console_legacy_when_no_dist(fake_console, empty_engine):
    (fake_console / "dist" / "assets").rmdir()
    (fake_console / "dist").rmdir()
    with TestClient(build_app(empty_engine, watch=False), base_url="http://127.0.0.1") as c:
        r = c.get("/")
        assert r.status_code == 200 and "legacy" in r.text
        assert r.headers["cache-control"] == "no-cache"
        js = c.get("/assets/app.js")
        assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
        assert c.get("/assets/app.css").headers["content-type"].startswith("text/css")
        assert c.get("/assets/evil.py").status_code == 404
        assert c.get("/favicon.svg").status_code == 404


def test_console_dist_preferred_and_safe(fake_console, empty_engine, tmp_path):
    dist = fake_console / "dist"
    (dist / "index.html").write_text("<html>새 콘솔</html>", encoding="utf-8")
    (dist / "assets" / "index-BxY12aZ3.js").write_text("export{}", encoding="utf-8")
    (dist / "assets" / "logo.svg").write_text("<svg/>", encoding="utf-8")
    (dist / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (dist / "manifest.webmanifest").write_text("{}", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")
    with TestClient(build_app(empty_engine, watch=False), base_url="http://127.0.0.1") as c:
        r = c.get("/")
        assert "새 콘솔" in r.text and r.headers["cache-control"] == "no-cache"
        h = c.get("/assets/index-BxY12aZ3.js")
        assert h.status_code == 200
        assert h.headers["cache-control"] == "public, max-age=31536000, immutable"
        assert h.headers["content-type"].startswith("text/javascript")
        assert c.get("/assets/logo.svg").headers["cache-control"] == "no-cache"
        # legacy names keep working while the legacy files exist
        assert c.get("/assets/app.js").status_code == 200
        assert c.get("/favicon.svg").headers["content-type"] == "image/svg+xml"
        assert c.get("/manifest.webmanifest").status_code == 200
        for bad in ("/assets/..%2f..%2fpyproject.toml", "/assets/..%2findex.html",
                    "/assets/%2e%2e/%2e%2e/secret.txt", "/assets/..\\..\\secret.txt",
                    "/assets/C:/Windows/win.ini", "/assets/.hidden",
                    "/assets/../../../secret.txt", "/index.html", "/secret.txt"):
            assert c.get(bad).status_code == 404, bad
        # API routes are never shadowed by the top-level static route
        assert c.get("/status").status_code == 200
        assert c.get("/health").json()["ok"] is True


def test_csrf_guard(empty_client):
    body = {"text": "csrf 테스트"}
    foreign = empty_client.post("/api/capture", json=body,
                                headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403 and "detail" in foreign.json()
    assert empty_client.post("/api/capture", json=body,
                             headers={"Origin": "null"}).status_code == 403
    assert empty_client.put("/api/note", json={"path": "x", "content": "y"},
                            headers={"Origin": "http://localhost:9999"}).status_code == 403
    for ok in ("http://127.0.0.1", "app://obsidian.md", "http://localhost:5173",
               "http://127.0.0.1:5173"):
        r = empty_client.post("/api/capture", json=body, headers={"Origin": ok})
        assert r.status_code == 200, ok
    assert empty_client.post("/api/capture", json=body).status_code == 200  # no Origin
    # GET is never blocked
    assert empty_client.get("/api/inbox", headers={"Origin": "https://evil.example"}
                            ).status_code == 200


def test_csrf_same_origin_and_configured(empty_engine):
    empty_engine.cfg.allowed_origins = ["https://my.tailnet.ts.net"]
    with TestClient(build_app(empty_engine, watch=False),
                    base_url="http://127.0.0.1:8377") as c:
        assert c.post("/api/capture", json={"text": "a"},
                      headers={"Origin": "http://127.0.0.1:8377"}).status_code == 200
        assert c.post("/api/capture", json={"text": "b"},
                      headers={"Origin": "https://my.tailnet.ts.net"}).status_code == 200
        assert c.post("/api/capture", json={"text": "c"},
                      headers={"Origin": "http://127.0.0.1:8378"}).status_code == 403


def test_body_caps_stream(empty_client, monkeypatch):
    monkeypatch.setitem(http_mod.BODY_LIMITS, "/api/import/", 1000)
    r = empty_client.post("/api/import/file", params={"name": "a.txt"}, content=b"x" * 5000)
    assert r.status_code == 413

    def gen():
        for _ in range(10):
            yield b"y" * 300

    r = empty_client.post("/api/import/file", params={"name": "a.txt"}, content=gen())
    assert r.status_code == 413
    monkeypatch.setitem(http_mod.BODY_LIMITS, "/api/", 200)
    r = empty_client.post("/api/capture", json={"text": "z" * 1000})
    assert r.status_code == 413


def test_config_daily_fields_tunable(empty_client, empty_engine):
    r = empty_client.patch("/api/config", json={"daily_folder": "Daily", "daily_format": "%Y/%m/%Y-%m-%d"})
    assert r.status_code == 200
    t = empty_client.get("/api/today", params={"date": "2026-12-04"}).json()
    assert t["daily"]["path"] == "Daily/2026/12/2026-12-04.md"
    assert empty_client.patch("/api/config", json={"daily_folder": "../밖"}).status_code == 400
    assert empty_client.patch("/api/config", json={"inbox_folder": "C:/x"}).status_code == 400


# --------------------------------------------------- non-blocking startup

def test_unloadable_embedding_model_never_blocks(engine):
    """Offline first run: the local model can never load. Startup, capture,
    file import, reads and POST /index must answer in seconds (lexical now,
    vectors back-filled later) · found live: capture hung on the 600 s
    default model wait."""
    engine.index()
    fake = engine.llm

    class Offline:
        def __getattr__(self, name):
            return getattr(fake, name)

        def load_embedder(self):
            raise OSError("offline: model download refused")

        def embed(self, *a, **kw):
            raise AssertionError("embed called while the model is not loaded")

    engine._llm = Offline()
    engine._emb_ready.clear()
    t0 = time.monotonic()
    with TestClient(build_app(engine, watch=False), base_url="http://127.0.0.1") as c:
        cap = c.post("/api/capture", json={"text": "오프라인에서 쓴 전세 메모"})
        assert cap.status_code == 200
        imp = c.post("/api/import/file", params={"name": "메모.txt"},
                     content="오프라인 가져오기 본문".encode())
        assert imp.status_code == 200
        assert c.get("/api/today").status_code == 200
        assert c.post("/index", json={}).status_code == 200
        hits = c.get("/search", params={"q": "오프라인에서 쓴 전세 메모", "k": 5}).json()
    assert time.monotonic() - t0 < 20
    assert engine.store.get_doc_by_path(cap.json()["path"]) is not None
    assert any(h["path"] == cap.json()["path"] for h in hits)

def test_background_startup_index_answers_immediately(engine, monkeypatch):
    import threading

    gate = threading.Event()
    real = engine.index

    def slow_index(*a, **kw):
        if kw.get("progress") is not None:
            gate.wait(10)
        return real(*a, **kw)

    monkeypatch.setattr(engine, "index", slow_index)
    app = build_app(engine, watch=False, background_index=True)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        t0 = time.monotonic()
        p = c.get("/api/index/progress").json()
        assert time.monotonic() - t0 < 5
        assert p["state"] == "indexing" and p["first_run"] is True
        assert c.get("/api/system").json()["onboarding"]["indexed_once"] is False
        assert c.get("/api/cases").status_code == 200   # reads don't wait on the lock
        cap = c.post("/api/capture", json={"text": "색인 중 기록"}).json()  # queued
        gate.set()
        for _ in range(200):
            p = c.get("/api/index/progress").json()
            if p["state"] != "indexing":
                break
            time.sleep(0.05)
        assert p["state"] == "idle" and p["phase"] == "done" and p["first_run"] is False
        assert p["done"] == p["total"] and p["percent"] == 100.0
        assert engine.store.get_doc_by_path(cap["path"]) is not None   # queued write indexed
        acts = c.get("/api/overview").json()["activity"]
        assert acts and acts[0]["kind"] == "startup"
