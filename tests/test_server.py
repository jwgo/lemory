import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from lemory.ingestion.indexer import SyncReport
from lemory.interfaces import http as http_mod
from lemory.interfaces.http import build_app
from lemory.storage import sqlite_store as store_mod


def test_server_endpoints(engine):
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        st = client.get("/status").json()
        assert st["documents"] == 4  # lifespan indexed the vault

        r = client.get("/search", params={"q": "pricing decision", "k": 3})
        assert r.status_code == 200
        hits = r.json()
        assert hits and {"path", "title", "text", "score"} <= set(hits[0])

        assert client.get("/search", params={"q": "  "}).status_code == 400

        r = client.post("/ask", json={"question": "what is atlas?"})
        assert r.status_code == 200
        body = r.json()
        assert body["answer"] == "fake answer [1]"
        assert body["sources"]

        r = client.post("/index", json={"full": False})
        assert r.status_code == 200
        assert r.json()["unchanged"] == 4


def test_note_exposes_indexed_text_content_hash(engine, vault):
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        raw = (vault / "Mercury Initiative.md").read_text(
            encoding="utf-8", errors="replace"
        )
        expected = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        body = client.get(
            "/api/note", params={"path": "Mercury Initiative.md"}
        ).json()
        assert body["content_hash"] == expected


@pytest.mark.parametrize(
    ("direct_url", "expected"),
    [
        (
            {
                "url": "https://github.com/jwgo/lemory.git",
                "vcs_info": {
                    "vcs": "git",
                    "commit_id": "254658d2207261257ecb91cea9133c2d7788d29a",
                },
            },
            "254658d2207261257ecb91cea9133c2d7788d29a",
        ),
        ({"url": "https://files.pythonhosted.org/lemory.whl"}, None),
        (None, None),
    ],
)
def test_build_commit_reads_vcs_direct_url(monkeypatch, direct_url, expected):
    class FakeDistribution:
        def read_text(self, filename):
            assert filename == "direct_url.json"
            return None if direct_url is None else json.dumps(direct_url)

    monkeypatch.setattr(
        "importlib.metadata.distribution", lambda name: FakeDistribution()
    )
    assert http_mod._build_commit() == expected


def test_health_exposes_build_commit(engine, monkeypatch):
    commit = "254658d2207261257ecb91cea9133c2d7788d29a"
    monkeypatch.setattr(http_mod, "_build_commit", lambda: commit)
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/health").json()["build_commit"] == commit


def test_index_exposes_bounded_errors(engine, monkeypatch):
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        errors = [f"note-{i}.md: {'x' * 800}" for i in range(25)]
        monkeypatch.setattr(
            engine,
            "index",
            lambda full=False, **kw: SyncReport(unchanged=4, errors=errors),
        )
        body = client.post("/index", json={"full": False}).json()
        assert body["error_count"] == 25
        assert len(body["errors"]) <= 20
        assert all(len(error) <= 500 for error in body["errors"])


def test_search_returns_typed_fts_failure(engine, monkeypatch):
    app = build_app(engine, watch=False)
    with TestClient(
        app, base_url="http://127.0.0.1", raise_server_exceptions=False
    ) as client:
        def fail_search(*args, **kwargs):
            raise store_mod.FtsQueryError("FTS query execution failed")

        monkeypatch.setattr(engine, "search", fail_search)
        response = client.get("/search", params={"q": "pricing", "mode": "bm25"})
        assert response.status_code >= 400
        assert response.json()["detail"]["code"] == "search_execution_failed"


def test_server_search_modes(engine):
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        for mode in ("hybrid", "vector", "bm25"):
            r = client.get("/search", params={"q": "pricing", "mode": mode})
            assert r.status_code == 200


def test_console_api(engine):
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        o = client.get("/api/overview").json()
        assert o["documents"] == 4 and "activity" in o and o["activity"]
        assert o["activity"][0]["kind"] == "startup"

        rows = client.get("/api/notes").json()
        assert len(rows) == 4
        assert {"path", "title", "tags", "mtime", "chunks", "links_out", "links_in"} <= set(rows[0])

        merc = next(r for r in rows if r["title"] == "Mercury Initiative")
        assert merc["links_out"] >= 1  # wikilink to Dana Petrov

        d = client.get("/api/note", params={"path": merc["path"]}).json()
        assert d["chunks"] and any(l["title"] == "Dana Petrov" for l in d["links_out"])
        dana = client.get("/api/note", params={"path": "Dana Petrov.md"}).json()
        assert any(l["title"] == "Mercury Initiative" for l in dana["links_in"])

        assert client.get("/api/note", params={"path": "nope.md"}).status_code == 404
        tags = client.get("/api/tags").json()
        assert any(t["tag"] == "project" for t in tags)


def test_console_config_roundtrip(engine):
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        cfg = client.get("/api/config").json()
        assert cfg["tunable"]["graph_expansion"] is True

        r = client.patch("/api/config", json={"graph_expansion": False, "per_doc_cap": 5})
        assert r.status_code == 200
        assert engine.cfg.graph_expansion is False and engine.cfg.per_doc_cap == 5

        # persisted to the vault's lemory.toml
        toml = (engine.cfg.resolved_vault() / "lemory.toml").read_text()
        assert "graph_expansion = false" in toml and "per_doc_cap = 5" in toml

        assert client.patch("/api/config", json={"vault": "/etc"}).status_code == 400
        assert client.patch("/api/config", json={"per_doc_cap": "abc"}).status_code == 400
        assert client.patch("/api/config", json={"context_style": "weird"}).status_code == 400


def test_console_ui_served(engine, tmp_path, monkeypatch):
    # hermetic: the legacy page (no built SPA), whatever console/dist holds
    import shutil

    import lemory.interfaces.http as http_mod

    legacy = tmp_path / "legacy-console"
    legacy.mkdir()
    real = http_mod.console_dir()
    for name in ("index.html", "app.css", "app.js"):
        shutil.copy(real / name, legacy / name)
    monkeypatch.setattr(http_mod, "console_dir", lambda: legacy)
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        home = client.get("/")
        assert home.status_code == 200 and "Lemory 콘솔" in home.text
        assert client.get("/assets/app.css").status_code == 200
        assert client.get("/assets/app.js").status_code == 200
        assert client.get("/assets/evil.py").status_code == 404


def test_index_plan_endpoint(engine, vault):
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # lifespan already indexed: nothing pending
        p = client.get("/api/index_plan").json()
        assert p["to_process"] == 0 and p["embeds_needed"] == 0
        assert "즉시" in p["eta"]

        # full re-index re-chunks everything, but cache absorbs the embeds
        p = client.get("/api/index_plan", params={"full": True}).json()
        assert p["to_process"] == engine.store.doc_count()
        assert p["embeds_needed"] == 0

        # a new note needs real embedding work
        (engine.cfg.resolved_vault() / "Planned Note.md").write_text("fresh content here")
        p = client.get("/api/index_plan").json()
        assert p["to_process"] == 1 and p["embeds_needed"] >= 1
        assert p["est_seconds"] > 0 and p["rate_chunks_per_s"] > 0


def test_config_persist_keeps_vault_key(engine):
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.patch("/api/config", json={"title_boost": 0.2})
        toml = (engine.cfg.resolved_vault() / "lemory.toml").read_text()
        assert "vault = " in toml and "title_boost = 0.2" in toml


def test_hit_recording_via_server_only(engine):
    app = build_app(engine, watch=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # library-level search must NOT record
        engine.search("pricing decision")
        rows = client.get("/api/notes").json()
        assert all(r["hits"] == 0 for r in rows)

        # server search + ask DO record
        client.get("/search", params={"q": "pricing decision", "k": 3})
        client.post("/ask", json={"question": "what is atlas?"})
        rows = client.get("/api/notes").json()
        hit_rows = [r for r in rows if r["hits"] > 0]
        assert hit_rows, "server usage should record hits"
        assert all(r["last_hit"] > 0 for r in hit_rows)

        # note detail carries the counter
        top = max(rows, key=lambda r: r["hits"])
        d = client.get("/api/note", params={"path": top["path"]}).json()
        assert d["hits"] >= 1


# --- graph export + skill packaging ----------------------------------------

def test_graph_html_selfcontained(engine, vault):
    engine.index()
    from lemory.interfaces.graph_html import graph_data, render_graph_html

    data = graph_data(engine)
    assert data["nodes"] and any(n["t"] == "Mercury Initiative" for n in data["nodes"])
    html = render_graph_html(engine)
    assert html.startswith("<!doctype html>")
    assert "Mercury Initiative" in html
    # self-contained: no external URLs
    assert "http://" not in html and "https://" not in html


def test_skill_render_and_targets(tmp_path):
    from lemory.interfaces.skills import render_skill, skill_target

    md = render_skill("claude-code", "/tmp/vault")
    assert md.startswith("---") and "lemory search" in md and "/tmp/vault" in md
    t = skill_target("claude-code", tmp_path, global_install=False)
    assert t == tmp_path / ".claude" / "skills" / "lemory-vault" / "SKILL.md"
    import pytest

    with pytest.raises(ValueError):
        render_skill("emacs", "/v")
