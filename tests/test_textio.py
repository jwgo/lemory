"""Notes are read whatever encoding a Korean Windows machine saved them in."""
from lemory.textio import decode_text, read_text_any

KO = "발효 온도는 4도씨로 유지한다. 회의는 목요일 3시."


def test_decode_utf8_and_bom():
    assert decode_text(KO.encode("utf-8")) == KO
    assert decode_text(b"\xef\xbb\xbf" + KO.encode("utf-8")) == KO


def test_decode_cp949_and_utf16():
    assert decode_text(KO.encode("cp949")) == KO
    assert decode_text(b"\xff\xfe" + KO.encode("utf-16-le")) == KO
    assert decode_text(b"\xfe\xff" + KO.encode("utf-16-be")) == KO
    assert decode_text("plain ascii with some text".encode("utf-16-le")) == "plain ascii with some text"


def test_decode_never_raises_on_binary():
    out = decode_text(bytes(range(256)) * 4)
    assert isinstance(out, str)


def test_read_text_any_normalises_newlines(tmp_path):
    p = tmp_path / "a.txt"
    p.write_bytes("가\r\n나\r다".encode("cp949"))
    assert read_text_any(p) == "가\n나\n다"


def test_cp949_note_is_indexed_searchable_and_greppable(engine, vault):
    """A note saved as "ANSI" by Notepad must index as Korean, not as U+FFFD."""
    (vault / "옛날 메모.md").write_bytes(("# 거래처 연락\n\n" + KO + " 담당자는 박서준 과장.").encode("cp949"))
    (vault / "bom.md").write_bytes(b"\xef\xbb\xbf" + "---\ntags: [bom]\n---\n보일러 점검은 11월 둘째 주.".encode("utf-8"))
    rep = engine.index()
    assert rep.errors == []
    hits = engine.search("발효 온도", k=3, mode="bm25")
    assert any(h.path == "옛날 메모.md" for h in hits)
    assert "�" not in engine.read_note("옛날 메모.md")
    res = engine.grep("박서준")
    assert any(n["path"] == "옛날 메모.md" for n in res["notes"])
    # the byte-order mark must not hide the frontmatter
    assert "﻿" not in engine.read_note("bom.md")
    assert any(h.path == "bom.md" for h in engine.search("보일러 점검", k=3, mode="bm25"))
