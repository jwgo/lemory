"""Web clipper: readable extraction (incl. Naver blog), charset detection,
SSRF refusal, redirect re-validation, byte cap. No real network."""
from __future__ import annotations

import httpx
import pytest

from lemory.ingestion import webclip
from lemory.ingestion.webclip import ClipError

ARTICLE = """<!doctype html><html><head><meta charset="utf-8">
<title>사이트 이름 - 전세 사기 예방법</title>
<meta property="og:title" content="전세 사기 예방법">
<meta property="og:site_name" content="가상 뉴스">
<script>var tracking = 1;</script><style>.x{}</style></head>
<body><nav class="gnb"><a href="/">홈</a><a href="/news">뉴스</a></nav>
<div class="sidebar">광고 광고 광고</div>
<article>
<h1>전세 사기 예방법</h1>
<p>전세 계약 전에 <strong>등기부등본</strong>을 꼭 확인하세요. 근저당이 많으면
위험합니다. <a href="/law/1">관련 법령</a>을 참고하세요.</p>
<h2>체크리스트</h2>
<ul><li>확정일자 받기</li><li>전입신고<ul><li>당일 처리</li></ul></li></ul>
<pre><code>보증금 = 매매가 * 0.7</code></pre>
<blockquote>보증보험 가입을 권합니다.</blockquote>
<img data-lazy-src="/img/a.png" src="data:," alt="그림 설명">
<table><tr><th>항목</th><th>기준</th></tr><tr><td>근저당</td><td>시세 30% 이하</td></tr></table>
<div style="display:none">숨은 글</div>
</article>
<footer class="footer">저작권 문구</footer></body></html>"""

NAVER = """<html><head><title>봄 여행 기록 : 네이버 블로그</title></head><body>
<div class="blog_header">블로그 메뉴 이웃추가</div>
<div class="se-title-text"><span>봄 여행 기록</span></div>
<div class="se-main-container">
<div class="se-component se-text"><p class="se-text-paragraph"><span>경주에 다녀왔다.</span></p>
<p class="se-text-paragraph"><span>벚꽃이 한창이었다.</span></p></div>
</div>
<div class="comment_area">댓글 1234</div></body></html>"""


def test_extract_article():
    ex = webclip.extract(ARTICLE, base_url="https://news.example.com/a/1")
    assert ex.title == "전세 사기 예방법" and ex.site == "가상 뉴스"
    md = ex.markdown
    assert "**등기부등본**" in md
    assert "[관련 법령](https://news.example.com/law/1)" in md
    assert "## 체크리스트" in md and "- 확정일자 받기" in md and "  - 당일 처리" in md
    assert "```" in md and "보증금 = 매매가 * 0.7" in md
    assert "> 보증보험 가입을 권합니다." in md
    assert "![그림 설명](https://news.example.com/img/a.png)" in md
    assert "| 항목 | 기준 |" in md and "| 근저당 | 시세 30% 이하 |" in md
    for junk in ("tracking", "광고", "저작권", "숨은 글", "홈"):
        assert junk not in md


def test_extract_naver_smart_editor():
    ex = webclip.extract(NAVER, base_url="https://m.blog.naver.com/someone/123")
    assert ex.title == "봄 여행 기록"
    assert "경주에 다녀왔다." in ex.markdown and "벚꽃이 한창이었다." in ex.markdown
    assert "댓글" not in ex.markdown and "이웃추가" not in ex.markdown


def test_naver_mobile_url():
    assert webclip.naver_mobile_url("https://blog.naver.com/someone/22334455") == \
        "https://m.blog.naver.com/someone/22334455"
    assert webclip.naver_mobile_url(
        "https://blog.naver.com/PostView.naver?blogId=some_one&logNo=99") == \
        "https://m.blog.naver.com/some_one/99"
    assert webclip.naver_mobile_url("https://example.com/a/1") is None


def test_decode_charsets():
    html = '<html><head><meta charset="euc-kr"></head><body>한글 본문</body></html>'
    data = html.encode("cp949")
    assert "한글 본문" in webclip.decode_html(data)
    assert "한글 본문" in webclip.decode_html(data, "EUC-KR")
    # no declaration at all: utf-8 fails → cp949 fallback
    assert webclip.decode_html("옛날 사이트".encode("cp949")) == "옛날 사이트"
    assert webclip.decode_html("﻿유니코드".encode("utf-8")) == "유니코드"


PUBLIC = lambda host, port: ["93.184.216.34"]  # noqa: E731


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)",
    "http://user:pw@example.com/", "http:///nohost",
])
def test_check_url_rejects_bad_schemes(url):
    with pytest.raises(ClipError):
        webclip.check_url(url, resolver=PUBLIC)


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254",
                                "::1", "::ffff:127.0.0.1", "0.0.0.0", "fc00::1", "224.0.0.1"])
def test_check_url_refuses_private_targets(ip):
    with pytest.raises(ClipError) as e:
        webclip.check_url("http://sneaky.example/", resolver=lambda h, p: [ip])
    assert "내부망" in str(e.value)
    # explicit opt-in (config capture_allow_private_urls) allows it
    assert webclip.check_url("http://sneaky.example/", allow_private=True,
                             resolver=lambda h, p: [ip])


def test_check_url_ip_literal_and_public():
    with pytest.raises(ClipError):
        webclip.check_url("http://127.0.0.1:8392/api/system")
    assert webclip.check_url("https://example.com/a?b=1", resolver=PUBLIC) == \
        "https://example.com/a?b=1"


def _resolver(table):
    return lambda host, port: [table.get(host, "93.184.216.34")]


def test_redirect_to_private_is_revalidated():
    def handler(req: httpx.Request):
        if req.url.host == "public.example":
            return httpx.Response(302, headers={"location": "http://internal.example/admin"})
        return httpx.Response(200, html="<p>비밀</p>")
    with pytest.raises(ClipError) as e:
        webclip.clip_url("http://public.example/", transport=httpx.MockTransport(handler),
                         resolver=_resolver({"internal.example": "10.1.2.3"}))
    assert "내부망" in str(e.value)


def test_redirect_loop_and_http_errors():
    loop = httpx.MockTransport(lambda r: httpx.Response(301, headers={"location": "/again"}))
    with pytest.raises(ClipError):
        webclip.clip_url("http://a.example/", transport=loop, resolver=PUBLIC)
    nf = httpx.MockTransport(lambda r: httpx.Response(404))
    with pytest.raises(ClipError) as e:
        webclip.clip_url("http://a.example/", transport=nf, resolver=PUBLIC)
    assert "404" in str(e.value)
    pdf = httpx.MockTransport(lambda r: httpx.Response(
        200, content=b"%PDF", headers={"content-type": "application/pdf"}))
    with pytest.raises(ClipError):
        webclip.clip_url("http://a.example/x.pdf", transport=pdf, resolver=PUBLIC)


def test_byte_cap_truncates_stream():
    big = b"<html><body><article><p>" + "가".encode() * 400_000 + b"</p></article></body></html>"
    t = httpx.MockTransport(lambda r: httpx.Response(
        200, content=big, headers={"content-type": "text/html; charset=utf-8"}))
    got = webclip.fetch("http://a.example/", transport=t, resolver=PUBLIC, max_bytes=50_000)
    assert got.truncated and len(got.body) == 50_000


def test_clip_follows_naver_mainframe_and_cp949():
    seen = []

    def handler(req: httpx.Request):
        seen.append(str(req.url))
        if req.url.host == "old.example":
            return httpx.Response(200, content=(
                '<html><head><title>옛 글</title></head><body><div id="content">'
                '<p>한글로 된 오래된 본문입니다. 충분히 긴 문장입니다.</p></div></body></html>'
            ).encode("cp949"), headers={"content-type": "text/html; charset=euc-kr"})
        if req.url.host == "m.blog.naver.com":
            return httpx.Response(200, html=NAVER)
        return httpx.Response(200, html='<iframe id="mainFrame" src="/PostView.naver?'
                                        'blogId=someone&amp;logNo=77"></iframe>')
    t = httpx.MockTransport(handler)
    clip = webclip.clip_url("https://blog.naver.com/someone/77", transport=t, resolver=PUBLIC)
    assert seen[0] == "https://m.blog.naver.com/someone/77"
    assert clip.title == "봄 여행 기록" and "경주에 다녀왔다." in clip.markdown
    assert clip.url == "https://blog.naver.com/someone/77"

    # a non-Naver page that embeds a mainFrame iframe is followed too
    seen.clear()
    def handler2(req):
        if req.url.path.startswith("/PostView"):
            return httpx.Response(200, html=NAVER)
        return httpx.Response(200, html='<iframe id="mainFrame" src="/PostView.naver?x=1"></iframe>')
    clip2 = webclip.clip_url("https://frame.example/p", transport=httpx.MockTransport(handler2),
                             resolver=PUBLIC)
    assert "벚꽃" in clip2.markdown

    old = webclip.clip_url("http://old.example/a", transport=t, resolver=PUBLIC)
    assert old.title == "옛 글" and "오래된 본문" in old.markdown


def test_capture_url_end_to_end_with_mock(engine, monkeypatch):
    """The capture path uses clip_url and honours the private-URL flag."""
    engine.index()
    calls = {}

    def fake_clip(url, **kw):
        calls.update(kw)
        return webclip.Clip(url=url, title="가짜 기사", markdown="본문 내용입니다.",
                            site="가상 뉴스")
    monkeypatch.setattr(webclip, "clip_url", fake_clip)
    rep = engine.capture(url="https://news.example.com/a/1", client="cli")
    assert rep["fetched"] is True and rep["title"] == "가짜 기사"
    assert calls.get("allow_private") is False
    raw = engine.read_note(rep["path"])
    assert "url: https://news.example.com/a/1" in raw and "본문 내용입니다." in raw
    assert "captured_by: cli" in raw and "status: inbox" in raw
