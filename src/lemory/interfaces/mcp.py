"""MCP server: expose the vault to Claude Desktop / Claude Code / any MCP client.

    lemory mcp --vault ~/Obsidian/MyVault

Claude Desktop config:

    {"mcpServers": {"lemory": {"command": "lemory", "args": ["mcp", "--vault", "~/Obsidian/MyVault"]}}}

Read tools: search_notes (ranked), grep_notes (exact match, line numbers),
read_note (line ranges), ask_notes (grounded answer, deep=true for the
multi-step loop), recent_notes, list_notes, vault_status, vault_context
(pre-assembled session context).
Write tools: save_memory (new Markdown note, never overwrites), append_note
(append-only), capture (inbox). `today` returns the day at a glance.
Transports: stdio (`lemory mcp`) and Streamable HTTP at /mcp on `lemory serve`
(same host guard / token auth as the rest of the server). Memories live as plain Markdown in the user's vault · visible
in Obsidian, versionable, no lock-in. The index refreshes incrementally
before each call if the vault changed, so results are always live.
"""

from __future__ import annotations
from ..textio import read_text_any

import json
from typing import Any

from ..engine import Engine


def run_mcp(engine: Engine, client: str = "mcp") -> None:
    """stdio transport (Claude Desktop / Claude Code / any MCP client)."""
    build_mcp(engine, client=client).run()


def mount_http(app, engine: Engine, state: dict | None = None,
               client: str = "mcp-http") -> None:
    """Streamable HTTP transport at POST/GET/DELETE /mcp on the HTTP server's
    own app, so the host guard, token auth and CSRF middleware apply as to
    every other route. Stateless + JSON responses: no session affinity to
    keep, and each call is one request/response. The SDK's session manager
    runs inside the app's lifespan."""
    from contextlib import asynccontextmanager

    from starlette.routing import Route

    mcp = build_mcp(engine, client=client, http=True)
    mcp.streamable_http_app()  # constructs the session manager
    manager = mcp.session_manager

    class _Endpoint:  # a class instance = a raw ASGI app to Starlette's Route
        async def __call__(self, scope, receive, send):
            await manager.handle_request(scope, receive, send)

    app.router.routes.append(Route("/mcp", endpoint=_Endpoint(),
                                   methods=["GET", "POST", "DELETE"]))
    inner = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(a):
        async with manager.run():
            async with inner(a) as st:
                yield st

    app.router.lifespan_context = lifespan
    if state is not None:
        state["mcp_http"] = True


def build_mcp(engine: Engine, client: str = "mcp", http: bool = False):
    """The FastMCP app with every tool registered, in a fixed order (tool
    lists are deterministic: registration order). `http=True` runs blocking
    tools on a worker thread so a slow ask never stalls the server loop, and
    leaves index freshness to the server's watcher."""
    import functools

    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    RO = ToolAnnotations(readOnlyHint=True)
    WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                            idempotentHint=False)

    if http:
        from mcp.server.transport_security import TransportSecuritySettings

        # our own host guard already wraps /mcp (it honours cfg.allowed_hosts)
        mcp = FastMCP("lemory", stateless_http=True, json_response=True,
                      transport_security=TransportSecuritySettings(
                          enable_dns_rebinding_protection=False))
    else:
        mcp = FastMCP("lemory")
        # startup sync never waits for a model that cannot load (offline):
        # notes go in lexical-only and vectors are back-filled later
        engine.index(embed_wait=0)
    _tool = mcp.tool

    class _Tools:
        @staticmethod
        def tool(**kw):
            def deco(fn):
                if not http:
                    return _tool(**kw)(fn)
                import anyio

                @functools.wraps(fn)
                async def run_in_thread(*a, **k):
                    return await anyio.to_thread.run_sync(functools.partial(fn, *a, **k))

                return _tool(**kw)(run_in_thread)
            return deco

    class _Engine:
        """engine proxy whose index() is a no-op over HTTP (the server's
        watcher keeps the index fresh; per-call syncs would contend with it)."""

        def __getattr__(self, name):
            if http and name in ("index", "sync_if_idle"):
                return lambda *a, **k: None
            return getattr(real, name)

    real = engine
    engine = _Engine()  # type: ignore[assignment]
    tools = _Tools()

    def _reference(as_of: str):
        """(reference time or None, error JSON or None) for an as_of argument."""
        value = str(as_of or "").strip()
        if not value:
            return None, None
        try:
            with real.as_of(value):  # parse only; nothing is searched
                pass
        except ValueError:
            return None, json.dumps({"error": f"as_of: unreadable date {value!r}", "hint": (
                "as_of는 YYYY-MM-DD 형식으로 주세요 (use YYYY-MM-DD, or leave it empty "
                "for today)")}, ensure_ascii=False)
        return value, None

    @tools.tool(annotations=RO)
    def search_notes(query: str, k: int = 8, response_format: str = "concise",
                     as_of: str = "") -> str:
        """Ranked search over the user's notes (meaning + keywords + links;
        Korean, typos, `folder:x tag:y after:2026-07` all work). Use it for
        questions in natural words. For an exact ID, name, number or quote
        use grep_notes instead; to read more of a hit, read_note(path).

        response_format: "concise" (default: title, path, heading, date and a
        ~300-char excerpt per hit) or "detailed" (the full chunk text).
        as_of: "YYYY-MM-DD" · the day the question is asked from, when that
        is not today: "지난주", "yesterday", "최근" are read against it."""
        engine.sync_if_idle()  # incremental, never stalls on the model
        k = max(1, min(int(k or 8), 30))
        detailed = str(response_format).lower().startswith("d")
        ref, err = _reference(as_of)
        if err:
            return err
        hits = engine.search(query, k=k, record=True, client=client, now=ref)
        if not hits:
            return json.dumps({"hits": [], "hint": (
                "검색 결과가 없습니다 · 다른 표현으로 다시 찾거나, 정확한 문자열(ID·이름·숫자)은 "
                "grep_notes에 더 짧게 넣어 보세요. (no match: rephrase, or try grep_notes "
                "with a shorter literal)")}, ensure_ascii=False)
        from datetime import datetime

        cap = 4000 if detailed else 300
        out = []
        for h in hits:
            text = " ".join(h.text.split()) if not detailed else h.text
            row = {"note": h.title, "path": h.path, "heading": h.heading,
                   "text": text if len(text) <= cap else text[:cap - 1] + "…",
                   "score": round(h.score, 4)}
            if h.doc_date > 0:
                row["date"] = datetime.fromtimestamp(h.doc_date).date().isoformat()
            if len(text) > cap:
                row["truncated"] = True
            out.append(row)
        return json.dumps(out, ensure_ascii=False)

    @tools.tool(annotations=RO)
    def grep_notes(pattern: str, regex: bool = False, folder: str = "",
                   ignore_case: bool = True, limit: int = 10, context_lines: int = 0,
                   response_format: str = "concise") -> str:
        """Exact-match search over the raw text of the user's notes: every
        note containing `pattern` (a literal by default, case-insensitive),
        ranked by match count, with the matching lines and their 1-based
        line numbers. Best for IDs (CUST-0088), names, numbers, quoted
        phrases · things ranked search may miss. Follow up with
        read_note(path, offset=<line>-1, limit=40) to read around a line.

        regex=true enables a safe regex subset. folder limits the scope.
        context_lines (0-5) adds surrounding lines. response_format
        "concise" (default) returns compact text; "detailed" returns JSON."""
        engine.sync_if_idle()
        try:
            res = engine.grep(pattern, regex=regex, ignore_case=ignore_case,
                              folder=folder or None, limit=max(1, min(int(limit or 10), 50)),
                              context_lines=context_lines)
        except ValueError as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)
        if str(response_format).lower().startswith("d"):
            return json.dumps(res, ensure_ascii=False)
        return engine.grep_text(res)

    @tools.tool(annotations=RO)
    def ask_notes(question: str, deep: bool = False, as_of: str = "") -> str:
        """Answer a question grounded ONLY in the user's notes, with [n]
        citations. deep=true lets the answer model run a few rounds of
        search / grep / read before answering (slower, more LLM calls) ·
        for multi-part questions or IDs the first pass leaves unexplained.
        as_of: "YYYY-MM-DD" · the day the question is asked from, when that
        is not today (relative dates are read against it)."""
        engine.sync_if_idle()
        ref, err = _reference(as_of)
        if err:
            return err
        try:
            ans = engine.ask(question, record=True, client=client, deep=bool(deep),
                             now=ref)
        except RuntimeError as e:
            return json.dumps({"error": str(e)[:300], "hint": (
                "답변 모델이 없습니다 · search_notes / grep_notes 로 근거를 직접 찾으세요. "
                "(no answer model: use search_notes / grep_notes directly)")},
                ensure_ascii=False)
        out: dict[str, Any] = {
            "answer": ans.text,
            "sources": [{"n": i, "note": h.title, "path": h.path}
                        for i, h in enumerate(ans.sources, 1)]}
        if deep:
            out["steps"] = [{k2: v for k2, v in s.items() if k2 != "label"}
                            for s in ans.steps]
            out["outcome"] = ans.outcome
        return json.dumps(out, ensure_ascii=False)

    @tools.tool(annotations=RO)
    def recent_notes(days: int = 7, limit: int = 20) -> str:
        """Notes the user touched in the last N days, newest first · for
        '요새 내가 뭐 했지?' style questions about recent activity."""
        from datetime import datetime

        engine.sync_if_idle()
        rows = engine.store.recent_docs(days, limit)
        return json.dumps(
            [{"date": datetime.fromtimestamp(ts).date().isoformat(), "note": d.title,
              "path": d.path} for ts, d in rows],
            ensure_ascii=False,
        )

    @tools.tool(annotations=RO)
    def read_note(path: str, offset: int = 0, limit: int = 200,
                  level: str = "full") -> str:
        """Read a note by its vault-relative path, at a loading tier.

        `level` controls token spend (tiered context loading): "abstract" =
        one L0 line to judge relevance, "overview" = the L1 heading skeleton
        with each section's opening (plan a drill-down), "full" = the raw
        markdown (L2). Tiers are derived from the file at read time — cheap,
        and they can never drift from the source. offset/limit are line-based
        and apply to the full view: offset is 0-based, so a grep_notes hit on
        line N is read with offset=N-1 (`first_line` echoes the 1-based
        number of the first returned line)."""
        try:
            target = engine.safe_path(path)  # rejects .., abs paths, siblings
        except ValueError:
            return json.dumps({"error": f"no such note: {path}"})
        if not target.is_file():
            return json.dumps({"error": f"no such note: {path} · "
                               "copy the path exactly from search_notes / grep_notes"},
                              ensure_ascii=False)
        if engine.note_private(path):
            return json.dumps({"error": f"private note (lemory: false or excluded folder): {path}"},
                              ensure_ascii=False)
        if level in ("abstract", "overview"):
            return json.dumps({"path": path, "level": level,
                               "content": engine.note_view(path, level=level)},
                              ensure_ascii=False)
        offset, limit = max(0, int(offset or 0)), max(1, min(int(limit or 200), 2000))
        lines = engine.split_lines(read_text_any(target))
        body = "\n".join(lines[offset : offset + limit])
        out: dict[str, Any] = {"path": path, "lines": len(lines), "offset": offset,
                               "first_line": offset + 1, "content": body}
        if offset + limit < len(lines):
            out["hint"] = f"more below: offset={offset + limit}"
        return json.dumps(out, ensure_ascii=False)

    @tools.tool(annotations=RO)
    def context_tree(folder: str = "", depth: int = 2, per: int = 6) -> str:
        """Browse the memory like a filesystem: the folder tree with note
        counts and a one-line L0 abstract per note (newest first, `per` per
        folder). Use this to orient before searching or drilling — it shows
        WHAT exists without spending tokens on content."""
        engine.sync_if_idle()
        return engine.context_tree(folder=folder, depth=depth, per=per)

    @tools.tool(annotations=RO)
    def list_notes(folder: str = "", limit: int = 100) -> str:
        """List note paths (optionally under a folder), newest-modified first ·
        browse the vault like a filesystem."""
        vault = engine.cfg.resolved_vault()
        try:
            base = engine.safe_path(folder) if folder else vault
        except ValueError:
            return json.dumps({"error": f"no such folder: {folder}"})
        if not base.is_dir():
            return json.dumps({"error": f"no such folder: {folder}"})
        files = sorted(base.rglob("*.md"), key=lambda p: -p.stat().st_mtime)[:limit]
        return json.dumps(
            [p.relative_to(vault).as_posix() for p in files], ensure_ascii=False
        )

    @tools.tool(annotations=RO)
    def related_notes(path: str, k: int = 8) -> str:
        """Notes related to a given note by content similarity (the note
        itself is the query). Use after read_note to explore context."""
        engine.sync_if_idle()
        return json.dumps(engine.related(path, k=k), ensure_ascii=False)

    @tools.tool(annotations=RO)
    def vault_status() -> str:
        """Index statistics for the connected vault."""
        return json.dumps(engine.status())

    @tools.tool(annotations=RO)
    def vault_context(max_chars: int = 2400) -> str:
        """Pre-assembled situational context in one cheap call: persona (who
        the user is), scene map (which contexts exist, hottest first), pinned
        anchors, open cases, recent activity. Call this at the START of a
        session · it is the top of the memory pyramid, always safe to inject.

        Drill-down budget: when this context is not enough, use read_note on
        a scene path for the full narrative, or recall/search_notes for
        specifics · at most ~3 searches per turn; if 3 searches find nothing,
        the information is not in memory, so answer from what you have."""
        engine.sync_if_idle()
        return engine.context(max_chars=max_chars)

    @tools.tool(annotations=WRITE)
    def consolidate_memory() -> str:
        """Promote new memories up the pyramid: L1 atoms (fact-sheet bullets +
        typed fragments) fold into L2 scene notes (living narratives, capped
        count) and the L3 persona note. Incremental and idempotent · call at
        session end after reflect. Everything written is a plain vault note."""
        engine.sync_if_idle()
        rep = engine.consolidate()
        return json.dumps({
            "atoms": rep.atoms,
            "scenes_updated": rep.scenes_updated,
            "scenes_created": rep.scenes_created,
            "absorbed_into_existing": rep.scenes_absorbed,
            "persona": rep.persona or None,
            "used_llm": rep.llm,
        }, ensure_ascii=False)

    @tools.tool(annotations=WRITE)
    def extract_skills(case: str = "") -> str:
        """Extract reusable SKILL documents from finished work threads (cases
        with no unresolved errors). Gated hard: if the thread is not a
        recurring, transferable, executable-by-a-stranger workflow, nothing
        is written · an empty result is the normal outcome. Skills land in
        스킬/*.md and are immediately searchable."""
        engine.sync_if_idle()
        written = engine.extract_skills(cases=[case] if case.strip() else None)
        return json.dumps({"skills_written": written}, ensure_ascii=False)

    @tools.tool(annotations=WRITE)
    def save_memory(content: str, title: str = "", folder: str = "memories",
                    tags: str = "") -> str:
        """Persist a memory as a NEW Markdown note in the user's vault (facts,
        decisions, preferences worth remembering across sessions). The note is
        immediately indexed and searchable, and visible in Obsidian. Never
        overwrites existing notes. `tags` is comma-separated."""
        tag_list = [t for t in (s.strip() for s in tags.split(",")) if t]
        try:
            path = engine.remember_note(content, title=title, folder=folder, tags=tag_list, client=client)
        except ValueError as e:
            return json.dumps({"error": str(e)})
        out: dict = {"saved": str(path)}
        related = getattr(path, "related", [])
        if related:
            # consolidation surface: the agent learns what the vault already
            # knows the moment it writes — a near-duplicate means "consider
            # citing/updating that note instead of stacking a copy"
            out["related_existing"] = related
            dup = next((r["title"] for r in related if r["near_duplicate"]), None)
            if dup:
                out["note"] = (f"possible duplicate of existing memory '{dup}' · "
                               "both are now linked via frontmatter")
        return json.dumps(out, ensure_ascii=False)

    # ---- agent working memory -------------------------------------------
    # remember → recall → reflect → resume_case: the loop that makes the next
    # session start where this one stopped. Fragments are ordinary vault
    # notes, so everything above (search_notes, read_note, the graph) sees
    # them too — the typed layer narrows, it never forks the store.

    @tools.tool(annotations=WRITE)
    def remember(content: str, type: str = "fact", topic: str = "",
                 case: str = "", phase: str = "", status: str = "",
                 anchor: bool = False, title: str = "", tags: str = "",
                 confidence: float | None = None) -> str:
        """Persist a TYPED memory fragment for future sessions.

        `type` is one of: fact (a stable truth), decision (a choice + reason),
        error (a failure; defaults to status=open until you mark it resolved),
        preference (how the user wants things done), procedure (repeatable
        steps), relation (how two things connect), episode (what happened),
        belief (an INFERENCE with `confidence` 0-1 · give it a stable title
        and re-remembering REVISES it in place, keeping a 변천 trail).

        `case` groups fragments into one work thread — pass the same case id
        all session, then `resume_case` rebuilds it next time. `anchor=true`
        pins the fragment into every future session's opening context; use it
        only for things that are always relevant.
        """
        tag_list = [t for t in (s.strip() for s in tags.split(",")) if t]
        try:
            path = engine.remember(content, type=type, topic=topic, case=case,
                             phase=phase, status=status, anchor=anchor,
                             title=title, tags=tag_list, client=client,
                             confidence=confidence)
        except ValueError as e:
            return json.dumps({"error": str(e)})
        out: dict = {"saved": str(path), "type": (type or "fact").lower()}
        related = getattr(path, "related", [])
        if related:
            out["related_existing"] = related
            dup = next((r["title"] for r in related if r["near_duplicate"]), None)
            if dup:
                out["note"] = (f"possible duplicate of existing memory '{dup}' — "
                               "both are now linked via frontmatter")
        return json.dumps(out, ensure_ascii=False)

    @tools.tool(annotations=RO)
    def recall(query: str = "", type: str = "", case: str = "", topic: str = "",
               status: str = "", since_days: int = 0, k: int = 8) -> str:
        """Recall memory fragments, narrowed by type/case/topic/status/recency
        and ranked by the full hybrid retriever (keyword + semantic + link
        graph + recency). Leave `query` empty to list a scope newest-first
        ("what do I know about case X").

        Prefer this over search_notes when you want remembered facts rather
        than the user's own notes."""
        engine.sync_if_idle()
        rows = engine.recall(query=query, type=type, case=case, topic=topic,
                       status=status, since_days=since_days, k=k)
        return json.dumps(rows, ensure_ascii=False)

    @tools.tool(annotations=WRITE)
    def reflect(summary: str, decisions: str = "", errors_resolved: str = "",
                next_steps: str = "", case: str = "", phase: str = "",
                notes_touched: str = "") -> str:
        """Close out a session: persist what happened as one episode fragment.

        Call this before the conversation ends. `decisions`, `errors_resolved`,
        `next_steps` and `notes_touched` are newline-separated lists. The next
        steps are what `resume_case` hands the next session, so write them as
        instructions to a stranger."""
        def _lines(s: str) -> list[str]:
            return [ln.strip() for ln in s.splitlines() if ln.strip()]

        try:
            path = engine.reflect(summary, decisions=_lines(decisions),
                            errors_resolved=_lines(errors_resolved),
                            next_steps=_lines(next_steps), case=case, phase=phase,
                            notes_touched=_lines(notes_touched), client=client)
        except ValueError as e:
            return json.dumps({"error": str(e)})
        return json.dumps({"saved": str(path)}, ensure_ascii=False)

    @tools.tool(annotations=RO)
    def resume_case(case: str) -> str:
        """Rebuild a work thread: timeline, decisions so far, still-unresolved
        errors, and the next steps the last session recorded. Call this when
        picking a case back up — it is the cheapest way to stop re-deriving
        what already happened. `brief` is a paste-ready summary."""
        engine.sync_if_idle()
        try:
            return json.dumps(engine.resume_case(case), ensure_ascii=False)
        except ValueError as e:
            return json.dumps({"error": str(e)})

    @tools.tool(annotations=RO)
    def list_cases(limit: int = 20) -> str:
        """Work threads with fragments, most recently touched first, with a
        count of unresolved errors each — "what was I in the middle of?"."""
        engine.sync_if_idle()
        return json.dumps(engine.open_cases(limit=limit), ensure_ascii=False)

    @tools.tool(annotations=WRITE)
    def anchor_note(path: str, pinned: bool = True) -> str:
        """Pin (or unpin) a note as core memory — it is injected into every
        future session's opening context via vault_context. Keep the pinned
        set small; it costs tokens on every session."""
        try:
            rel = engine.set_anchor(path, on=pinned, client=client)
        except ValueError as e:
            return json.dumps({"error": str(e)})
        return json.dumps({"path": rel, "anchor": bool(pinned)}, ensure_ascii=False)

    @tools.tool(annotations=RO)
    def suggest_links(path: str = "", k: int = 12) -> str:
        """Unlinked-mention [[link]] suggestions: notes whose text mentions
        another note's title without linking it. Pass a vault-relative path
        for one note's suggestions (both directions), or leave empty for the
        vault's top suggestions. Each row carries the mention's sentence."""
        engine.sync_if_idle()
        try:
            rows = engine.link_suggestions(path=path or None, k=k)
        except ValueError as e:
            return json.dumps({"error": str(e)})
        return json.dumps({"suggestions": rows}, ensure_ascii=False)

    @tools.tool(annotations=WRITE)
    def append_note(path: str, content: str) -> str:
        """Append a timestamped section to an existing vault note (running
        logs, decision records). Creates the note if missing. Cannot modify
        existing content · append-only by design."""
        try:
            rel = engine.append_note(path, content, client=client)
        except ValueError as e:
            return json.dumps({"error": str(e)})
        return json.dumps({"appended": rel}, ensure_ascii=False)

    # ---- second-brain entry points (structured results) -----------------
    @tools.tool(annotations=WRITE, structured_output=True)
    def capture(text: str = "", url: str = "", title: str = "",
                tags: str = "") -> dict[str, Any]:
        """Drop something into the inbox (받은함) to sort later: a thought, a
        quote, or a URL (the page is fetched and saved as Markdown; a failed
        fetch still keeps the link). Returns the new note's path and filing
        suggestions. `tags` is comma-separated."""
        if not (text.strip() or url.strip()):
            return {"error": "text 또는 url이 필요합니다"}
        if url.strip() and not url.strip().lower().startswith(("http://", "https://")):
            return {"error": "url은 http(s)만 지원합니다"}
        tag_list = [t for t in (s.strip() for s in tags.split(",")) if t]
        try:
            return engine.capture(text=text[:200_000], url=url.strip(), title=title,
                                  tags=tag_list, source="mcp", client=client)
        except (ValueError, OSError) as e:
            return {"error": str(e)[:300]}

    @tools.tool(annotations=RO, structured_output=True)
    def today(date: str = "") -> dict[str, Any]:
        """The user's day at a glance: today's daily note, notes touched,
        open tasks and what is due · the cheapest 'what am I doing today?'.
        `date` is YYYY-MM-DD (default: today, local time)."""
        try:
            return engine.today(date=date or None)
        except ValueError as e:
            return {"error": str(e)[:300]}

    return mcp
