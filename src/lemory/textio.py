"""Reading text files the way a Korean Windows machine actually has them.

Most notes are UTF-8, but a vault collected over years also holds files saved
by older Notepad ("ANSI" = CP949), exports from Korean office tools (CP949 or
UTF-16), and UTF-8 with a byte-order mark. Reading those as UTF-8 with
``errors="replace"`` turns every Hangul syllable into U+FFFD: the note indexes
as garbage, never matches a search, and an edit that writes it back destroys
the original. So every note read goes through :func:`decode_text`.

Order matters: UTF-8 is tried first because valid UTF-8 Korean is almost never
valid CP949 by accident in the other direction, while nearly any byte string
"decodes" as CP949-with-replacement. CP949 is only accepted when it decodes
strictly.
"""
from __future__ import annotations

from pathlib import Path

_BOM_UTF8 = b"\xef\xbb\xbf"


def decode_text(data: bytes) -> str:
    """Bytes of a text file → str. Never raises."""
    if data.startswith(_BOM_UTF8):
        return data[3:].decode("utf-8", "replace")
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le", "replace")
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be", "replace")
    sample = data[:4000]
    if len(sample) >= 4 and sample.count(0) > len(sample) // 5:
        # BOM-less UTF-16: mostly-ASCII text has a NUL in every other byte.
        # Checked before UTF-8 because NUL bytes are valid UTF-8 too.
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


def read_text_any(path: "Path | str") -> str:
    """Read a text file whatever its encoding (UTF-8, UTF-8 BOM, UTF-16, CP949),
    with universal newlines like ``Path.read_text``. Raises OSError like
    ``read_text`` does when the file cannot be opened."""
    text = decode_text(Path(path).read_bytes())
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text
