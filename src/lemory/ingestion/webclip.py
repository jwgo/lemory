"""Web clipper: fetch a page and turn its readable part into Markdown.

Stdlib-only extraction (`html.parser`), no readability/bs4 dependency:

* a light, forgiving DOM is built from the token stream (implicit closes for
  `p`/`li`/`td`…, void elements, stray end tags ignored);
* chrome is dropped (script/style/nav/aside/footer/forms and elements whose
  class/id/role says navigation, comments, share bars, ads);
* the content root is chosen: Naver blog containers (`se-main-container`,
  `postViewArea`) → `<article>` → `<main>` → content-hinted containers →
  the densest block by text-minus-link-text → `<body>`;
* the root renders to Markdown: headings, paragraphs, lists (nested), links
  (absolutized), emphasis, inline/fenced code, quotes, images, simple tables.

Fetching is http/https only, with a wall-clock deadline, a byte cap, manual
redirects (each hop re-validated) and refusal of hosts that resolve to
loopback/private/link-local/reserved addresses unless explicitly allowed ·
SSRF hygiene even for a local app, because a captured URL can come from a
share target or an agent.

Naver blog posts live inside an iframe (`mainFrame` → `PostView.naver`); a
`blog.naver.com/<id>/<logNo>` URL is rewritten to the mobile form
(`m.blog.naver.com`), which serves the body directly, and any page that still
carries a `mainFrame` iframe is followed one level.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Callable, Optional
from urllib.parse import parse_qs, urljoin, urlsplit

MAX_BYTES = 2_000_000
TIMEOUT_S = 10.0
MAX_REDIRECTS = 5
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 Lemory-Clipper")


class ClipError(ValueError):
    """Fetch/extract failure with a Korean, user-facing message."""

    status = 400


# ===================================================================== DOM

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
         "meta", "param", "source", "track", "wbr", "keygen"}
_DROP = {"script", "style", "noscript", "template", "svg", "math", "canvas",
         "iframe", "object", "nav", "aside", "footer", "form", "button",
         "select", "textarea", "input", "label", "dialog", "head"}
_BLOCK = {"p", "div", "section", "article", "main", "header", "ul", "ol", "li",
          "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "table",
          "tr", "td", "th", "thead", "tbody", "tfoot", "dl", "dt", "dd",
          "figure", "figcaption", "hr", "br", "address", "details", "summary"}
_JUNK_TOKENS = {"nav", "navbar", "navigation", "menu", "gnb", "lnb", "snb",
                "footer", "sidebar", "breadcrumb", "breadcrumbs", "advert",
                "advertisement", "ads", "ad", "banner", "share", "sharing",
                "social", "comment", "comments", "cookie", "cookies", "popup",
                "modal", "subscribe", "newsletter", "related", "recommend",
                "pagination", "pager", "toolbar", "skip", "sr-only", "blind"}
_CONTENT_TOKENS = {"content", "post", "article", "entry", "story", "body",
                   "post-content", "entry-content", "article-body",
                   "article_body", "post_content", "view", "contents", "main"}
_NAVER_ROOT = re.compile(r"\b(se-main-container|se_component_wrap|"
                         r"__se_component_area)\b")
_NAVER_ID = {"postViewArea", "post-view", "viewTypeSelector"}
_TOKEN_SPLIT = re.compile(r"[\s_\-]+")


@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)  # Node | str
    parent: Optional["Node"] = None

    def cls(self) -> str:
        return f"{self.attrs.get('class') or ''} {self.attrs.get('id') or ''}"

    def iter(self):
        yield self
        for c in self.children:
            if isinstance(c, Node):
                yield from c.iter()

    def text(self) -> str:
        out: list[str] = []
        for c in self.children:
            out.append(c if isinstance(c, str) else c.text())
        return "".join(out)


class _TreeBuilder(HTMLParser):
    _AUTO_CLOSE = {
        "p": {"p"}, "li": {"li"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"},
        "tr": {"tr", "td", "th"}, "td": {"td", "th"}, "th": {"td", "th"},
        "option": {"option"},
    }
    _SCOPE = {"ul", "ol", "table", "dl", "div", "section", "article", "body",
              "blockquote", "td", "th", "li"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]
        self.meta: dict[str, str] = {}
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content"):
                self.meta.setdefault(key, a["content"])
            if a.get("charset"):
                self.meta.setdefault("charset", a["charset"])
            return
        if tag == "title":
            self._in_title = True
            return
        closes = self._AUTO_CLOSE.get(tag)
        if closes:
            for i in range(len(self.stack) - 1, 0, -1):
                t = self.stack[i].tag
                if t in closes:
                    del self.stack[i:]
                    break
                if t in self._SCOPE and t != tag:
                    break
        node = Node(tag, a, parent=self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        tag = tag.lower()
        if tag not in _VOID and len(self.stack) > 1 and self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return
        # stray end tag: ignore

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if data:
            self.stack[-1].children.append(data)


def parse_html(html: str) -> _TreeBuilder:
    b = _TreeBuilder()
    try:
        b.feed(html)
        b.close()
    except Exception:  # html.parser is forgiving; never let a page crash a clip
        pass
    return b


# ============================================================ content root

def _tokens(node: Node) -> set[str]:
    raw = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}".lower()
    toks = set(raw.split())
    for t in list(toks):
        toks.update(x for x in _TOKEN_SPLIT.split(t) if x)
    return toks


def _is_junk(node: Node) -> bool:
    if node.tag in _DROP:
        return True
    if node.attrs.get("hidden") is not None and "hidden" in node.attrs:
        return True
    style = node.attrs.get("style", "").replace(" ", "").lower()
    if "display:none" in style or "visibility:hidden" in style:
        return True
    role = node.attrs.get("role", "").lower()
    if role in ("navigation", "banner", "contentinfo", "complementary", "search"):
        return True
    if node.attrs.get("aria-hidden", "").lower() == "true":
        return True
    if node.tag in ("article", "main", "body", "#root"):
        return False
    # whole class tokens only (never substrings: 'shadow' contains 'ad')
    return bool(_tokens(node) & _JUNK_TOKENS) and not _NAVER_ROOT.search(node.cls())


def _text_len(node: Node, memo: dict | None = None) -> tuple[int, int]:
    """(visible text length, link text length) excluding junk subtrees.
    Memoized per node so scoring every candidate stays linear."""
    if memo is not None and id(node) in memo:
        return memo[id(node)]
    total = link = 0
    for c in node.children:
        if isinstance(c, str):
            total += len(c.strip())
        elif not _is_junk(c):
            t, l = _text_len(c, memo)
            total += t
            link += t if c.tag == "a" else l
    if memo is not None:
        memo[id(node)] = (total, link)
    return total, link


def find_content_root(tree: _TreeBuilder) -> Node:
    root = tree.root
    nodes = list(root.iter())
    memo: dict = {}
    # 1) Naver blog containers (SmartEditor ONE, then the legacy editor)
    for n in nodes:
        if _NAVER_ROOT.search(n.attrs.get("class", "")):
            return n
    for n in nodes:
        if n.attrs.get("id") in _NAVER_ID:
            return n

    def best(cands: list[Node]) -> Optional[Node]:
        scored = []
        for n in cands:
            t, l = _text_len(n, memo)
            if t >= 80:
                scored.append((t - 2 * l, n))
        if not scored:
            return None
        return max(scored, key=lambda x: x[0])[1]

    for tag in ("article", "main"):
        b = best([n for n in nodes if n.tag == tag])
        if b is not None:
            return b
    hinted = [n for n in nodes if n.tag in ("div", "section", "td")
              and (_tokens(n) & _CONTENT_TOKENS) and not _is_junk(n)]
    b = best(hinted)
    if b is not None:
        return b
    # densest block: containers whose own paragraph children carry the text
    blocks = []
    for n in nodes:
        if n.tag not in ("div", "section", "td") or _is_junk(n):
            continue
        direct = sum(len(c.text().strip()) for c in n.children
                     if isinstance(c, Node) and c.tag in ("p", "pre", "blockquote",
                                                          "ul", "ol", "h2", "h3"))
        direct += sum(len(c.strip()) for c in n.children if isinstance(c, str))
        if direct >= 140:
            blocks.append((direct, n))
    if blocks:
        return max(blocks, key=lambda x: x[0])[1]
    body = next((n for n in nodes if n.tag == "body"), None)
    return body or root


# ============================================================== markdown

_WS = re.compile(r"[ \t\r\f\v\u00a0\u200b]+")


class _MD:
    def __init__(self, base_url: str):
        self.base = base_url

    def url(self, href: str) -> str:
        href = (href or "").strip()
        if not href or href.startswith(("javascript:", "data:", "mailto:", "#")):
            return "" if not href.startswith("mailto:") else href
        try:
            return urljoin(self.base, href) if self.base else href
        except ValueError:
            return ""

    # inline content of a node (no block breaks except <br>)
    def inline(self, node: Node) -> str:
        out: list[str] = []
        for c in node.children:
            if isinstance(c, str):
                out.append(_WS.sub(" ", c.replace("\n", " ")))
                continue
            if _is_junk(c):
                continue
            t = c.tag
            if t == "br":
                out.append("  \n")
            elif t == "img":
                out.append(self.image(c))
            elif t == "a":
                txt = self.inline(c).strip()
                href = self.url(c.attrs.get("href", ""))
                if txt and href and href.startswith(("http://", "https://", "mailto:")):
                    out.append(f"[{txt.replace(']', '').replace('[', '')}]({href})")
                else:
                    out.append(txt)
            elif t in ("strong", "b"):
                txt = self.inline(c).strip()
                out.append(f"**{txt}**" if txt else "")
            elif t in ("em", "i"):
                txt = self.inline(c).strip()
                out.append(f"*{txt}*" if txt else "")
            elif t == "code":
                txt = c.text().strip()
                out.append(f"`{txt}`" if txt else "")
            elif t in ("del", "s", "strike"):
                txt = self.inline(c).strip()
                out.append(f"~~{txt}~~" if txt else "")
            else:
                out.append(self.inline(c))
        return "".join(out)

    def image(self, n: Node) -> str:
        src = (n.attrs.get("data-lazy-src") or n.attrs.get("data-src")
               or n.attrs.get("src") or "")
        src = self.url(src)
        if not src.startswith(("http://", "https://")):
            return ""
        alt = (n.attrs.get("alt") or "").replace("]", "").replace("[", "").strip()
        return f"![{alt}]({src})"

    def blocks(self, node: Node, depth: int = 0) -> list[str]:
        """Block-level rendering → list of Markdown blocks."""
        out: list[str] = []
        buf: list[Node | str] = []

        def flush():
            if not buf:
                return
            holder = Node("#inline", children=list(buf))
            txt = self.inline(holder).strip()
            if txt:
                out.append(_escape_block(txt))
            buf.clear()

        for c in node.children:
            if isinstance(c, str) or (c.tag not in _BLOCK and c.tag != "img"):
                if isinstance(c, Node) and _is_junk(c):
                    continue
                buf.append(c)
                continue
            if c.tag == "img":
                buf.append(c)
                continue
            if _is_junk(c):
                continue
            flush()
            t = c.tag
            if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
                txt = self.inline(c).strip()
                if txt:
                    out.append("#" * int(t[1]) + " " + txt.replace("\n", " "))
            elif t == "p":
                txt = self.inline(c).strip()
                if txt:
                    out.append(_escape_block(txt))
            elif t == "br":
                continue
            elif t == "hr":
                out.append("---")
            elif t == "pre":
                code = c.text().strip("\n")
                if code.strip():
                    out.append(f"```\n{code}\n```")
            elif t == "blockquote":
                inner = self.blocks(c, depth)
                if inner:
                    out.append("\n".join("> " + ln if ln else ">"
                                         for ln in "\n\n".join(inner).splitlines()))
            elif t in ("ul", "ol"):
                lst = self.list(c, depth)
                if lst:
                    out.append(lst)
            elif t == "table":
                tbl = self.table(c)
                if tbl:
                    out.append(tbl)
            elif t == "dl":
                for d in c.children:
                    if isinstance(d, Node) and d.tag in ("dt", "dd"):
                        txt = self.inline(d).strip()
                        if txt:
                            out.append(f"**{txt}**" if d.tag == "dt" else txt)
            else:
                out.extend(self.blocks(c, depth))
        flush()
        return out

    def list(self, node: Node, depth: int) -> str:
        lines: list[str] = []
        n = 0
        for li in node.children:
            if not isinstance(li, Node) or li.tag != "li" or _is_junk(li):
                continue
            n += 1
            marker = f"{n}." if node.tag == "ol" else "-"
            inline_parts: list = []
            nested: list[str] = []
            for c in li.children:
                if isinstance(c, Node) and c.tag in ("ul", "ol"):
                    sub = self.list(c, depth + 1)
                    if sub:
                        nested.append(sub)
                elif isinstance(c, Node) and c.tag in ("p", "div") and not _is_junk(c):
                    inline_parts.append(c)
                    inline_parts.append(" ")
                else:
                    inline_parts.append(c)
            txt = self.inline(Node("#li", children=inline_parts)).strip()
            txt = re.sub(r"\s*\n\s*", " ", txt)
            pad = "  " * depth
            if txt:
                lines.append(f"{pad}{marker} {txt}")
            lines.extend(nested)
        return "\n".join(lines)

    def table(self, node: Node) -> str:
        rows: list[list[str]] = []
        for tr in node.iter():
            if tr.tag != "tr":
                continue
            cells = [self.inline(td).strip().replace("|", "\\|").replace("\n", " ")
                     for td in tr.children if isinstance(td, Node) and td.tag in ("td", "th")]
            if any(cells):
                rows.append(cells)
        if not rows:
            return ""
        if len(rows) == 1 or max(len(r) for r in rows) == 1:
            # layout table / single column: plain paragraphs read better
            return "\n\n".join(" ".join(r) for r in rows if " ".join(r).strip())
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        head = "| " + " | ".join(rows[0]) + " |"
        sep = "| " + " | ".join("---" for _ in range(width)) + " |"
        body = ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join([head, sep, *body])


def _escape_block(txt: str) -> str:
    # a paragraph that starts with '#'/'>'/'1.' would change meaning in Markdown
    txt = re.sub(r"[ \t]+\n", "\n", txt).strip()
    if re.match(r"^(#{1,6}\s|>|\d+\.\s|[-+*]\s)", txt):
        txt = "\\" + txt
    return txt


@dataclass
class Extracted:
    title: str
    markdown: str
    site: str = ""


def extract(html: str, base_url: str = "") -> Extracted:
    """Readable Markdown + title from an HTML document."""
    tree = parse_html(html)
    meta = tree.meta
    title = (meta.get("og:title") or meta.get("twitter:title")
             or tree.title or "").strip()
    root = find_content_root(tree)
    # Naver SmartEditor puts the post title in its own component outside the
    # body container
    for n in tree.root.iter():
        cls = n.attrs.get("class", "")
        if "se-title-text" in cls or "pcol1" in cls.split() or "htitle" in cls.split():
            t = " ".join(n.text().split())
            if t:
                title = t
                break
    if not title:
        h1 = next((n for n in tree.root.iter() if n.tag == "h1"), None)
        title = " ".join(h1.text().split()) if h1 else ""
    title = re.sub(r"\s*[:|·-]\s*네이버\s*블로그\s*$", "", " ".join(title.split()))
    md = _MD(base_url)
    blocks = md.blocks(root)
    text = "\n\n".join(b for b in blocks if b.strip())
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    site = meta.get("og:site_name", "").strip()
    return Extracted(title=title[:200], markdown=text, site=site)


# =============================================================== charsets

_META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9_\-]+)""", re.I)


def _norm_charset(cs: str) -> str:
    cs = (cs or "").strip().strip("\"'").lower()
    if cs in ("euc-kr", "euckr", "ks_c_5601-1987", "ksc5601", "x-windows-949",
              "windows-949", "ms949", "uhc"):
        return "cp949"
    return cs


def decode_html(data: bytes, header_charset: str = "") -> str:
    """Bytes → text: BOM → HTTP charset → <meta charset> → strict UTF-8 →
    CP949 (old Korean sites) → UTF-8 with replacement."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    meta = _META_CHARSET.search(data[:4096])
    meta_cs = meta.group(1).decode("ascii", "ignore") if meta else ""
    for cs in (_norm_charset(header_charset), _norm_charset(meta_cs)):
        if cs:
            try:
                return data.decode(cs)
            except (LookupError, UnicodeDecodeError):
                pass
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp949")
    except UnicodeDecodeError:
        return data.decode("utf-8", "replace")


# ================================================================ fetching

Resolver = Callable[[str, int], list[str]]


def _system_resolve(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    return sorted({i[4][0] for i in infos})


def _blocked_ip(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped is not None:
        a = a.ipv4_mapped
    return bool(a.is_private or a.is_loopback or a.is_link_local or a.is_multicast
                or a.is_reserved or a.is_unspecified
                or (isinstance(a, ipaddress.IPv6Address) and a.is_site_local))


def check_url(url: str, allow_private: bool = False,
              resolver: Optional[Resolver] = None) -> str:
    """Validate a URL for fetching; returns it normalized or raises ClipError."""
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        raise ClipError("올바른 URL이 아닙니다")
    if parts.scheme.lower() not in ("http", "https"):
        raise ClipError("http/https 주소만 가져올 수 있습니다")
    host = parts.hostname
    if not host:
        raise ClipError("URL에 호스트가 없습니다")
    if parts.username or parts.password:
        raise ClipError("계정 정보가 들어간 URL은 가져오지 않습니다")
    if not allow_private:
        try:
            port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
        except ValueError:
            raise ClipError("URL의 포트가 올바르지 않습니다")
        try:
            ips = (resolver or _system_resolve)(host, port)
        except (OSError, UnicodeError):
            raise ClipError(f"호스트를 찾을 수 없습니다: {host}")
        if not ips or any(_blocked_ip(ip) for ip in ips):
            raise ClipError("내부망/로컬 주소는 가져오지 않습니다 "
                            "(설정 capture_allow_private_urls로 허용 가능)")
    return parts.geturl()


_NAVER_PATH = re.compile(r"^/([A-Za-z0-9_\-]+)/(\d+)")


def naver_mobile_url(url: str) -> Optional[str]:
    """blog.naver.com/<id>/<logNo> (or PostView.naver?blogId=&logNo=) →
    the mobile post URL that serves the body without the mainFrame iframe."""
    p = urlsplit(url)
    host = (p.hostname or "").lower()
    if host not in ("blog.naver.com", "m.blog.naver.com"):
        return None
    m = _NAVER_PATH.match(p.path)
    if m:
        blog, log = m.group(1), m.group(2)
    else:
        q = parse_qs(p.query)
        blog = (q.get("blogId") or [""])[0]
        log = (q.get("logNo") or [""])[0]
        if not (blog and log.isdigit() and re.fullmatch(r"[A-Za-z0-9_\-]+", blog)):
            return None
    return f"https://m.blog.naver.com/{blog}/{log}"


_MAINFRAME = re.compile(
    r"""<iframe[^>]*\bid\s*=\s*["']mainFrame["'][^>]*>""", re.I)
_SRC = re.compile(r"""\bsrc\s*=\s*["']([^"']+)["']""", re.I)


@dataclass
class Fetched:
    url: str
    status: int
    content_type: str
    charset: str
    body: bytes
    truncated: bool = False


def fetch(url: str, *, allow_private: bool = False, timeout: float = TIMEOUT_S,
          max_bytes: int = MAX_BYTES, transport=None,
          resolver: Optional[Resolver] = None) -> Fetched:
    """GET with manual redirects (every hop re-validated), a wall-clock
    deadline over the WHOLE exchange (httpx timeouts are per operation), and
    a byte cap (the body is truncated at the cap, not loaded whole)."""
    import httpx

    deadline = time.monotonic() + timeout
    cur = check_url(url, allow_private, resolver)
    with httpx.Client(transport=transport, follow_redirects=False,
                      timeout=httpx.Timeout(timeout),
                      headers={"User-Agent": USER_AGENT,
                               "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
                               "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.6"}) as client:
        for _hop in range(MAX_REDIRECTS + 1):
            if time.monotonic() > deadline:
                raise ClipError("시간 초과 (10초)")
            try:
                with client.stream("GET", cur) as r:
                    if r.status_code in (301, 302, 303, 307, 308):
                        loc = r.headers.get("location", "")
                        if not loc:
                            raise ClipError("리다이렉트 대상이 없습니다")
                        cur = check_url(urljoin(cur, loc), allow_private, resolver)
                        continue
                    if r.status_code >= 400:
                        raise ClipError(f"페이지를 가져오지 못했습니다 (HTTP {r.status_code})")
                    buf = bytearray()
                    truncated = False
                    for chunk in r.iter_bytes():
                        buf.extend(chunk)
                        if len(buf) >= max_bytes:
                            del buf[max_bytes:]
                            truncated = True
                            break
                        if time.monotonic() > deadline:
                            raise ClipError("시간 초과 (10초)")
                    ctype = r.headers.get("content-type", "")
                    cs = ""
                    m = re.search(r"charset=([^\s;]+)", ctype, re.I)
                    if m:
                        cs = m.group(1)
                    return Fetched(url=str(cur), status=r.status_code,
                                   content_type=ctype.split(";")[0].strip().lower(),
                                   charset=cs, body=bytes(buf), truncated=truncated)
            except httpx.HTTPError as e:
                raise ClipError(f"페이지를 가져오지 못했습니다: {type(e).__name__}")
        raise ClipError("리다이렉트가 너무 많습니다")


@dataclass
class Clip:
    url: str
    title: str
    markdown: str
    site: str = ""


def clip_url(url: str, *, allow_private: bool = False, transport=None,
             resolver: Optional[Resolver] = None, timeout: float = TIMEOUT_S,
             max_bytes: int = MAX_BYTES) -> Clip:
    """Fetch + extract. Raises ClipError (with a Korean message) on failure ·
    callers save a bookmark note instead."""
    start = time.monotonic()
    target = naver_mobile_url(url) or url
    got = fetch(target, allow_private=allow_private, transport=transport,
                resolver=resolver, timeout=timeout, max_bytes=max_bytes)
    if got.content_type and not (got.content_type.startswith("text/")
                                 or "html" in got.content_type
                                 or "xml" in got.content_type):
        raise ClipError(f"웹 페이지가 아닙니다 ({got.content_type})")
    html = decode_html(got.body, got.charset)
    if got.content_type == "text/plain":
        title = url.rsplit("/", 1)[-1] or url
        return Clip(url=url, title=title, markdown=html.strip())
    # desktop Naver blog: the post lives in the mainFrame iframe
    m = _MAINFRAME.search(html)
    if m:
        src = _SRC.search(m.group(0))
        if src:
            inner_url = urljoin(got.url, src.group(1).replace("&amp;", "&"))
            inner_url = naver_mobile_url(inner_url) or inner_url
            left = max(1.0, timeout - (time.monotonic() - start))
            got = fetch(inner_url, allow_private=allow_private, transport=transport,
                        resolver=resolver, timeout=left, max_bytes=max_bytes)
            html = decode_html(got.body, got.charset)
    ex = extract(html, base_url=got.url)
    if not ex.markdown.strip():
        raise ClipError("본문을 찾지 못했습니다")
    return Clip(url=url, title=ex.title, markdown=ex.markdown, site=ex.site)
