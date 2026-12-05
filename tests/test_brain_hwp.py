"""HWPX → Markdown (stdlib only; the fixture is built here with zipfile)
and the generic file import (POST /api/import/file, Engine.import_file)."""
from __future__ import annotations

import io
import zipfile

import pytest

from lemory.ingestion import hwp

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HH = "http://www.hancom.co.kr/hwpml/2011/head"

HEADER = f"""<?xml version="1.0" encoding="UTF-8"?>
<hh:head xmlns:hh="{HH}"><hh:refList><hh:styles>
<hh:style id="0" type="PARA" name="바탕글" engName="Normal"/>
<hh:style id="2" type="PARA" name="개요 1" engName="Outline 1"/>
<hh:style id="3" type="PARA" name="개요 2" engName="Outline 2"/>
</hh:styles></hh:refList></hh:head>"""


def _p(text, style="0"):
    return f'<hp:p styleIDRef="{style}"><hp:run><hp:t>{text}</hp:t></hp:run></hp:p>'


SECTION0 = f"""<?xml version="1.0" encoding="UTF-8"?>
<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="{HP}">
{_p("임대차 계약 검토", "2")}
{_p("계약 당사자는 다음과 같다.")}
<hp:p styleIDRef="0"><hp:run><hp:t>첫 줄<hp:lineBreak/>둘째 줄<hp:tab/>탭</hp:t></hp:run></hp:p>
<hp:p styleIDRef="0"><hp:run><hp:tbl>
<hp:tr><hp:tc><hp:subList>{_p("항목")}</hp:subList></hp:tc><hp:tc><hp:subList>{_p("금액")}</hp:subList></hp:tc></hp:tr>
<hp:tr><hp:tc><hp:subList>{_p("보증금")}{_p("(전세)")}</hp:subList></hp:tc><hp:tc><hp:subList>{_p("3억|원")}</hp:subList></hp:tc></hp:tr>
</hp:tbl></hp:run></hp:p>
{_p("세부 사항", "3")}
</hs:sec>"""

SECTION1 = f"""<?xml version="1.0" encoding="UTF-8"?>
<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" xmlns:hp="{HP}">
{_p("두 번째 구역의 문단")}
</hs:sec>"""

HPF = """<?xml version="1.0" encoding="UTF-8"?>
<opf:package xmlns:opf="http://www.idpf.org/2007/opf/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<opf:metadata><opf:title>계약서 검토 메모</opf:title></opf:metadata></opf:package>"""


def make_hwpx(sections=(SECTION0, SECTION1), title=True, extra=None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", "application/hwp+zip")
        zf.writestr("Contents/header.xml", HEADER)
        # deliberately out of order: section10 must sort after section2
        for i, s in reversed(list(enumerate(sections))):
            zf.writestr(f"Contents/section{i}.xml", s)
        if title:
            zf.writestr("Contents/content.hpf", HPF)
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_hwpx_to_markdown():
    title, md = hwp.hwpx_to_markdown(make_hwpx())
    assert title == "계약서 검토 메모"
    assert md.startswith("# 임대차 계약 검토")
    assert "## 세부 사항" in md
    assert "첫 줄\n둘째 줄\t탭" in md
    assert "| 항목 | 금액 |" in md and "| --- | --- |" in md
    assert "| 보증금<br>(전세) | 3억\\|원 |" in md
    assert md.index("세부 사항") < md.index("두 번째 구역의 문단")


def test_hwpx_section_order_is_numeric():
    secs = [SECTION1.replace("두 번째 구역의 문단", f"구역 {i}") for i in range(12)]
    _, md = hwp.hwpx_to_markdown(make_hwpx(secs, title=False))
    order = [md.index(f"구역 {i}\n") if i < 11 else md.index("구역 11") for i in range(12)]
    assert order == sorted(order)


def test_hwpx_rejects_garbage_and_dtd():
    with pytest.raises(hwp.HwpError):
        hwp.hwpx_to_markdown(b"not a zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", "application/hwp+zip")
    with pytest.raises(hwp.HwpError):
        hwp.hwpx_to_markdown(buf.getvalue())
    bomb = SECTION1.replace('<?xml version="1.0" encoding="UTF-8"?>',
                            '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]>')
    with pytest.raises(hwp.HwpError):
        hwp.hwpx_to_markdown(make_hwpx([bomb]))


def test_hwp5_without_parser_is_415(monkeypatch):
    monkeypatch.setattr(hwp, "hwp5_available", lambda: False)
    import builtins
    real_import = builtins.__import__

    def no_olefile(name, *a, **kw):
        if name == "olefile":
            raise ImportError("no olefile")
        return real_import(name, *a, **kw)
    monkeypatch.setattr(builtins, "__import__", no_olefile)
    with pytest.raises(hwp.HwpUnsupported) as e:
        hwp.hwp5_to_markdown(b"\xd0\xcf\x11\xe0" + b"\0" * 100)
    assert e.value.status == 415 and "hwpx" in str(e.value).lower()


def test_import_file_endpoint(client, engine, monkeypatch):
    r = client.post("/api/import/file", params={"name": "../../계약서.hwpx"},
                    content=make_hwpx())
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) >= {"path", "title", "kind", "chars", "original"}
    assert body["kind"] == "hwpx" and body["title"] == "계약서 검토 메모"
    assert body["path"] == "받은함/계약서 검토 메모.md"
    assert body["original"] == "받은함/첨부/계약서.hwpx"
    assert engine.safe_path(body["original"]).read_bytes()[:2] == b"PK"
    raw = engine.read_note(body["path"])
    assert "status: inbox" in raw and "kind: hwpx" in raw and "# 임대차 계약 검토" in raw
    assert any(i["path"] == body["path"] for i in client.get("/api/inbox").json()["items"])

    # same name again never clobbers
    r2 = client.post("/api/import/file", params={"name": "계약서.hwpx"}, content=make_hwpx())
    assert r2.json()["path"] == "받은함/계약서 검토 메모 2.md"
    assert r2.json()["original"] == "받은함/첨부/계약서 2.hwpx"

    t = client.post("/api/import/file", params={"name": "메모.txt"},
                    content="오늘 생각한 것\n둘째 줄".encode("cp949"))
    assert t.status_code == 200 and t.json()["kind"] == "txt"
    assert "오늘 생각한 것" in engine.read_note(t.json()["path"])

    m = client.post("/api/import/file", params={"name": "노트.md"},
                    content="---\ntags: [기존]\n---\n# 노트\n본문".encode())
    assert m.status_code == 200 and m.json()["original"] is None
    raw_md = engine.read_note(m.json()["path"])
    assert "tags: [기존]" in raw_md or "- 기존" in raw_md
    assert "status: inbox" in raw_md and "# 노트" in raw_md

    assert client.post("/api/import/file", params={"name": "a.pdf"},
                       content=b"%PDF").status_code == 415
    assert client.post("/api/import/file", params={"name": "a.hwpx"},
                       content=b"junk").status_code == 400
    assert client.post("/api/import/file", params={"name": "a.txt"},
                       content=b"").status_code == 400
    assert client.post("/api/import/file", content=b"x").status_code in (400, 422)

    monkeypatch.setattr(hwp, "hwp5_available", lambda: False)
    if not hwp.hwp5_available():
        import importlib.util
        if importlib.util.find_spec("olefile") is None:
            h = client.post("/api/import/file", params={"name": "옛문서.hwp"},
                            content=b"\xd0\xcf\x11\xe0" + b"\0" * 100)
            assert h.status_code == 415 and "detail" in h.json()
