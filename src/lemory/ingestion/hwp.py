"""Hancom Office documents → Markdown.

* ``.hwpx`` (OWPML, the default format since 한글 2014+/2022): a ZIP of XML.
  ``Contents/section*.xml`` holds ``hp:p`` paragraphs made of ``hp:run``s with
  ``hp:t`` text; tables (``hp:tbl`` → ``hp:tr`` → ``hp:tc`` → ``hp:subList``
  → ``hp:p``) sit INSIDE a run, so the walk is recursive and in document
  order. Heading levels come from the paragraph style names in
  ``Contents/header.xml`` ("개요 1" → ``#``, "개요 2" → ``##`` …). Pure stdlib.
* ``.hwp`` (HWP 5.0 binary, an OLE compound file of zlib-compressed record
  streams): only when the optional ``olefile`` package is importable
  (``pip install 'lemory[hwp]'``). Paragraph text records are decoded
  directly; there is no rendering engine involved.

Hostile input hygiene: per-entry and total decompressed size caps (zip
bombs), DOCTYPE refusal (entity expansion), and encrypted/distribution
documents are refused with a Korean message.
"""

from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ET

MAX_ENTRY_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024
HWP_EXTRA = "hwp"


class HwpError(ValueError):
    status = 400


class HwpUnsupported(HwpError):
    status = 415


def hwp5_available() -> bool:
    try:
        import olefile  # noqa: F401
    except Exception:
        return False
    return True


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _read_xml(zf: zipfile.ZipFile, name: str, budget: list[int]) -> ET.Element:
    info = zf.getinfo(name)
    if info.file_size > MAX_ENTRY_BYTES:
        raise HwpError(f"문서 구성요소가 너무 큽니다: {name}")
    budget[0] += info.file_size
    if budget[0] > MAX_TOTAL_BYTES:
        raise HwpError("문서가 너무 큽니다 (압축 해제 크기 초과)")
    with zf.open(info) as fh:
        data = fh.read(MAX_ENTRY_BYTES + 1)
    if len(data) > MAX_ENTRY_BYTES:
        raise HwpError(f"문서 구성요소가 너무 큽니다: {name}")
    if b"<!DOCTYPE" in data[:4096] or b"<!ENTITY" in data[:65536]:
        raise HwpError("DTD가 포함된 XML은 처리하지 않습니다")
    try:
        return ET.fromstring(data)
    except ET.ParseError as e:
        raise HwpError(f"HWPX XML을 읽지 못했습니다 ({name}): {e}")


def _heading_styles(zf: zipfile.ZipFile, budget: list[int]) -> dict[str, int]:
    """style id → heading level, from header.xml style names."""
    out: dict[str, int] = {}
    names = [n for n in zf.namelist() if n.lower().endswith("header.xml")]
    if not names:
        return out
    try:
        root = _read_xml(zf, names[0], budget)
    except HwpError:
        return out
    for el in root.iter():
        if _local(el.tag) != "style":
            continue
        name = (el.get("name") or "") + " " + (el.get("engName") or "")
        sid = el.get("id")
        if sid is None:
            continue
        m = re.search(r"개요\s*(\d)|Outline\s*(\d)", name, re.I)
        if m:
            out[sid] = min(6, int(m.group(1) or m.group(2)))
        elif re.search(r"^\s*(제목|Title)\b", name):
            out[sid] = 1
    return out


class _HwpxWalker:
    def __init__(self, headings: dict[str, int]):
        self.headings = headings

    def run_text(self, el: ET.Element) -> str:
        """Text of an hp:t element: text, tabs, line breaks, then tails."""
        parts = [el.text or ""]
        for c in el:
            n = _local(c.tag)
            if n == "tab":
                parts.append("\t")
            elif n in ("lineBreak", "br"):
                parts.append("\n")
            elif n in ("nbSpace", "fwSpace"):
                parts.append(" ")
            parts.append(c.tail or "")
        return "".join(parts)

    def paragraph(self, p: ET.Element, in_cell: bool = False) -> list[str]:
        """One hp:p → blocks (a paragraph may contain tables)."""
        blocks: list[str] = []
        buf: list[str] = []

        def flush():
            txt = "".join(buf).strip()
            buf.clear()
            if txt:
                level = self.headings.get(p.get("styleIDRef", ""), 0)
                if level and not in_cell and len(txt) <= 120:
                    blocks.append("#" * level + " " + txt.replace("\n", " "))
                else:
                    blocks.append(txt)

        def visit(el: ET.Element):
            for c in el:
                n = _local(c.tag)
                if n == "t":
                    buf.append(self.run_text(c))
                elif n == "tbl":
                    flush()
                    tbl = self.table(c)
                    if tbl:
                        blocks.append(tbl)
                elif n in ("pic", "picture", "img"):
                    buf.append("(그림)")
                elif n in ("p",):
                    # nested paragraph (text boxes, footnotes): its own block
                    flush()
                    blocks.extend(self.paragraph(c, in_cell))
                elif n in ("secPr", "ctrl", "linesegarray", "colPr", "fieldBegin",
                           "fieldEnd", "header", "footer", "pageNum"):
                    continue
                else:
                    visit(c)

        visit(p)
        flush()
        return blocks

    def cell_text(self, tc: ET.Element) -> str:
        parts: list[str] = []
        for el in tc.iter():
            if _local(el.tag) == "subList":
                for p in el:
                    if _local(p.tag) == "p":
                        parts.extend(self.paragraph(p, in_cell=True))
                break
        else:
            for p in tc:
                if _local(p.tag) == "p":
                    parts.extend(self.paragraph(p, in_cell=True))
        txt = "<br>".join(x.replace("\n", "<br>") for x in parts if x.strip())
        return txt.replace("|", "\\|")

    def table(self, tbl: ET.Element) -> str:
        rows: list[list[str]] = []
        for tr in tbl:
            if _local(tr.tag) != "tr":
                continue
            cells = [self.cell_text(tc) for tc in tr if _local(tc.tag) == "tc"]
            if cells:
                rows.append(cells)
        if not rows:
            return ""
        width = max(len(r) for r in rows)
        if width == 1:
            return "\n\n".join(r[0] for r in rows if r[0].strip())
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |",
                 "| " + " | ".join(["---"] * width) + " |"]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join(lines)


def _section_key(name: str) -> int:
    m = re.search(r"section(\d+)\.xml$", name, re.I)
    return int(m.group(1)) if m else 10**6


def hwpx_to_markdown(data: bytes) -> tuple[str, str]:
    """(title, markdown) from .hwpx bytes. Title = the document's own title
    metadata when present, else ''."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise HwpError("HWPX 파일이 아닙니다 (ZIP 형식이 아님)")
    with zf:
        names = zf.namelist()
        sections = sorted((n for n in names
                           if re.search(r"(^|/)Contents/section\d+\.xml$", n, re.I)),
                          key=_section_key)
        if not sections:
            raise HwpError("HWPX 본문(Contents/section*.xml)을 찾지 못했습니다")
        budget = [0]
        walker = _HwpxWalker(_heading_styles(zf, budget))
        blocks: list[str] = []
        for name in sections:
            root = _read_xml(zf, name, budget)
            for p in root:
                if _local(p.tag) == "p":
                    blocks.extend(walker.paragraph(p))
        title = ""
        hpf = next((n for n in names if n.lower().endswith("content.hpf")), None)
        if hpf:
            try:
                meta = _read_xml(zf, hpf, budget)
                for el in meta.iter():
                    if _local(el.tag) == "title" and (el.text or "").strip():
                        title = el.text.strip()
                        break
            except HwpError:
                pass
    md = "\n\n".join(b for b in blocks if b.strip())
    return title, re.sub(r"\n{3,}", "\n\n", md).strip()


# ------------------------------------------------------------------ HWP 5

_HWPTAG_PARA_TEXT = 0x10 + 51
# control characters that occupy 8 WCHARs (16 bytes) in PARA_TEXT
_EXT_CTRL = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def _para_text(payload: bytes) -> str:
    out: list[str] = []
    i, n = 0, len(payload) - 1
    while i < n:
        ch = payload[i] | (payload[i + 1] << 8)
        if ch < 32:
            if ch in _EXT_CTRL:
                if ch == 9:
                    out.append("\t")
                i += 16
                continue
            if ch == 10:
                out.append("\n")
            elif ch == 13:
                out.append("\n")
            i += 2
            continue
        out.append(chr(ch))
        i += 2
    return "".join(out)


def hwp5_to_markdown(data: bytes) -> tuple[str, str]:
    if not hwp5_available():
        raise HwpUnsupported(
            "HWP(한글 5.0 바이너리) 파일은 선택 기능이 필요합니다 · "
            f"pip install 'lemory[{HWP_EXTRA}]' (olefile) 로 설치하거나, "
            "한글에서 'HWPX로 저장'한 파일을 올려 주세요")
    import olefile

    try:
        ole = olefile.OleFileIO(io.BytesIO(data))
    except Exception:
        raise HwpError("HWP 파일이 아닙니다 (OLE 형식이 아님)")
    with ole:
        if not ole.exists("FileHeader"):
            raise HwpError("HWP 파일 헤더가 없습니다")
        header = ole.openstream("FileHeader").read()
        flags = struct.unpack("<I", header[36:40])[0] if len(header) >= 40 else 0
        compressed = bool(flags & 0x1)
        if flags & 0x2:
            raise HwpError("암호가 걸린 HWP 문서는 가져올 수 없습니다")
        if flags & 0x4:
            raise HwpError("배포용 HWP 문서는 가져올 수 없습니다")
        sections = sorted(
            ("/".join(e) for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText"
             and re.fullmatch(r"Section\d+", e[1])),
            key=lambda s: int(s.rsplit("Section", 1)[1]))
        paras: list[str] = []
        total = 0
        for s in sections:
            raw = ole.openstream(s).read()
            if compressed:
                try:
                    d = zlib.decompressobj(-15)
                    raw = d.decompress(raw, MAX_ENTRY_BYTES)
                except zlib.error:
                    raise HwpError("HWP 본문 압축을 풀지 못했습니다")
            total += len(raw)
            if total > MAX_TOTAL_BYTES:
                raise HwpError("문서가 너무 큽니다")
            pos = 0
            while pos + 4 <= len(raw):
                (hdr,) = struct.unpack_from("<I", raw, pos)
                pos += 4
                tag, size = hdr & 0x3FF, (hdr >> 20) & 0xFFF
                if size == 0xFFF:
                    if pos + 4 > len(raw):
                        break
                    (size,) = struct.unpack_from("<I", raw, pos)
                    pos += 4
                if tag == _HWPTAG_PARA_TEXT:
                    txt = _para_text(raw[pos:pos + size]).strip()
                    if txt:
                        paras.append(txt)
                pos += size
    md = "\n\n".join(paras)
    return "", re.sub(r"\n{3,}", "\n\n", md).strip()
