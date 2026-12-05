"""HERB -> 8 product vaults (seeded pick). One dated note per Slack channel-day
(speaker-turn layout, one marker per message), one note per document, meeting
transcript, meeting chat, URL and PR (artifact id in frontmatter and as a
marker), plus the metadata/* employee and customer directory, which HERB
names as the allowed RAG source for people (its product `team`/`customers`
fields are oracle-only and are never written).

Gold = `citations` (artifact ids). Slack citations are message ids, credited
per retrieved chunk; other artifacts are credited by any chunk of their note.
"""
from __future__ import annotations

import json
import random
import shutil
from collections import defaultdict
from pathlib import Path

from suite_common import (SEED, answer_sample, chat_note, check_markers_unique, mark,
                          prepared_dir, save_prepared, slug, strata_counts, write_note)

NAME = "herb"
BASE = "data/herb"
N_PRODUCTS = 8


def _people_notes(vault: Path, root: Path) -> int:
    n = 0
    emp = json.loads((root / BASE / "metadata/employee.json").read_text(encoding="utf-8"))
    for eid, e in (emp.items() if isinstance(emp, dict) else ((x.get("employee_id"), x) for x in emp)):
        body = "\n".join(f"- {k}: {v}" for k, v in e.items())
        write_note(vault, f"people/{slug(eid)}.md", f"# {e.get('name', eid)} ({eid})\n\n{body}",
                   {"employee_id": eid})
        n += 1
    cust = json.loads((root / BASE / "metadata/customers_data.json").read_text(encoding="utf-8"))
    for c in (cust if isinstance(cust, list) else cust.values()):
        cid = c.get("id", "")
        body = "\n".join(f"- {k}: {v}" for k, v in c.items())
        write_note(vault, f"customers/{slug(cid)}.md", f"# {c.get('name', cid)} ({cid})\n\n{body}",
                   {"customer_id": cid})
        n += 1
    return n


def _msg_text(m: dict) -> tuple[str, str, str]:
    msg = m.get("Message") or {}
    user = (msg.get("User") or {})
    text = user.get("text") or msg.get("text") or m.get("message") or ""
    return (user.get("userId") or m.get("sender") or "?", text,
            user.get("timestamp") or m.get("timestamp") or "")


def build_product(root: Path, vault: Path, d: dict) -> dict:
    note_unit: dict[str, str] = {}
    units: dict[str, list] = {}
    msg_note: dict[str, str] = {}
    days: dict[tuple[str, str], list] = defaultdict(list)
    for m in d.get("slack", []):
        ch = (m.get("Channel") or {}).get("name", "slack")
        spk, text, ts = _msg_text(m)
        days[(ch, ts[:10])].append((ts, spk, text, m["id"]))
        for r in m.get("ThreadReplies") or []:
            rs, rt, rts = _msg_text(r)
            rid = r.get("id") or (r.get("Message") or {}).get("User", {}).get("utterranceID")
            days[(ch, ts[:10])].append((rts or ts, rs, "↳ " + rt, rid))
    for (ch, day), msgs in days.items():
        msgs.sort(key=lambda x: x[0])
        rel, u = chat_note(vault, f"slack/{slug(ch)}/{day}.md", f"#{ch} {day}", day or None,
                           [(spk, text, mid) for _, spk, text, mid in msgs],
                           {"channel": ch, "source": "slack"})
        units[rel] = u
        for uid, _ in u:
            msg_note[uid] = rel

    def single(folder: str, aid: str, title: str, body: str, fm: dict) -> None:
        rel = write_note(vault, f"{folder}/{slug(aid, 80)}.md",
                         f"# {title}\n\n{mark(aid)}\n\n{body}", {"artifact_id": aid, **fm})
        note_unit[rel] = aid

    for doc in d.get("documents", []):
        single("documents", doc["id"], f"{doc.get('type', 'Document')}: {doc['id']}",
               doc.get("content", ""), {"date": doc.get("date", "")[:10], "author": doc.get("author"),
                                         "type": doc.get("type"), "link": doc.get("document_link")})
    for mt in d.get("meeting_transcripts", []):
        single("meetings", mt["id"], f"Meeting {mt['id']}", mt.get("transcript", ""),
               {"date": mt.get("date", "")[:10], "document_type": mt.get("document_type"),
                "participants": mt.get("participants")})
    for mc in d.get("meeting_chats", []):
        text = mc.get("text", "")
        single("meeting_chats", mc["id"], f"Meeting chat {mc['id']}", text,
               {"date": text[:10] if text[:4].isdigit() else ""})
    for u in d.get("urls", []):
        single("links", u["id"], u.get("description", u["id"])[:100],
               f"{u.get('link', '')}\n\n{u.get('description', '')}", {"link": u.get("link")})
    for pr in d.get("prs", []):
        reviews = "\n".join(f"- {(r.get('user') or {}).get('login', '?')} {r.get('state', '')}: "
                            f"{r.get('comment', '')}" for r in pr.get("reviews") or [])
        body = (f"{pr.get('summary', '')}\n\n- link: {pr.get('link')}\n- author: "
                f"{(pr.get('user') or {}).get('login')}\n- state: {pr.get('state')}, merged: "
                f"{pr.get('merged')}\n\n## Reviews\n{reviews}")
        single("prs", pr["id"], f"PR: {pr.get('title', pr['id'])}", body,
               {"date": str(pr.get("created_at", ""))[:10]})
    all_ids = list(note_unit.values()) + list(msg_note)
    return {"note_unit": note_unit, "units": units, "markers": check_markers_unique(all_ids),
            "_msg_note": msg_note}


def prepare(root: Path) -> None:
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    products = sorted(p.stem for p in (root / BASE / "products").glob("*.json"))
    picked = sorted(random.Random(SEED).sample(products, N_PRODUCTS))
    items: list[dict] = []
    units_by_vault: dict[str, dict] = {}
    stats: dict = {"products": picked, "dropped_citations": 0, "directory_notes": 0}
    for prod in picked:
        d = json.loads((root / BASE / "products" / f"{prod}.json").read_text(encoding="utf-8"))
        vault = pd / "vaults" / prod
        data = build_product(root, vault, d)
        stats["directory_notes"] = _people_notes(vault, root)
        msg_note = data.pop("_msg_note")
        rel_of = {**{v: k for k, v in data["note_unit"].items()}, **msg_note}
        units_by_vault[prod] = data
        for i, q in enumerate(d.get("answerable_questions", [])):
            cites = [c for c in q.get("citations", []) if c in rel_of]
            stats["dropped_citations"] += len(q.get("citations", [])) - len(cites)
            gt = q.get("ground_truth")
            items.append({"id": f"{prod}-a{i:03d}", "vault": prod, "type": q.get("type", "?"),
                          "query": q["question"], "question_date": None,
                          "gold_units": sorted(set(cites)),
                          "gold_notes": sorted({rel_of[c] for c in cites}),
                          "answer": json.dumps(gt, ensure_ascii=False) if not isinstance(gt, str) else gt,
                          "abstain": False})
        for i, q in enumerate(d.get("unanswerable_questions", [])):
            text = q if isinstance(q, str) else q.get("question", "")
            items.append({"id": f"{prod}-u{i:03d}", "vault": prod, "type": "unanswerable",
                          "query": text, "question_date": None, "gold_units": [], "gold_notes": [],
                          "answer": "(unanswerable from the product's artifacts)", "abstain": True})
    retr = [q for q in items if not q["abstain"] and q["gold_units"]]
    absq = [q for q in items if q["abstain"]]
    ans = answer_sample(retr, absq, key=lambda q: q["type"], n=60, n_abs=10)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = [q for q in items if q["id"] in rset | aset]
    for q in keep:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
    stats["unanswerable_kept_aside"] = len(absq)
    save_prepared(root, NAME, keep, units_by_vault,
                  meta={"vault_layout": "slack/<channel>/<YYYY-MM-DD>.md ('**<userId>**: ^lm-<msg id> "
                        "text'), documents/, meetings/, meeting_chats/, links/, prs/ (one note per "
                        "artifact, artifact_id frontmatter + marker), people/ + customers/ from "
                        "metadata/*", **stats},
                  manifest={"source": "Salesforce/HERB (CC BY-NC 4.0)", "products": picked,
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "unanswerable_ids": sorted(q["id"] for q in absq),
                            "strata": strata_counts(retr, lambda q: q["type"]),
                            "answer_strata": strata_counts(ans, lambda q: q["type"])})
