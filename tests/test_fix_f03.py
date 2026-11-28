"""F-03: RSS bodies over 2 MiB or with a DTD are refused before parsing; headline text has control chars stripped.

Fixtures only; ContextFeed._get is replaced, so no network.

Plan note: FIXES.md calls the `[:160]`/`[:400]` truncation "existing". Before this fix the title was not truncated
and the summary was cut at 600 chars; the merged code now caps title at 160 and summary at 400 (README F-18 text
also says 400). These tests assert the plan's caps (title <= 160, summary <= 400).
"""

from __future__ import annotations

import asyncio

import pytest

from ctb.market import context as ctx
from ctb.market.context import RSS_FEEDS, ContextFeed, _clean
from ctb.market.store import MarketStore

MIB2 = 2 * 1024 * 1024
URLS = list(RSS_FEEDS.values())
SOURCES = list(RSS_FEEDS.keys())

# Shapes modelled on the three real feeds (namespaces, CDATA, HTML in description, dc/media/content elements).
COINDESK = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:atom="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/" version="2.0">
<channel><title><![CDATA[CoinDesk: Bitcoin, Ethereum, Crypto News and Price Data]]></title>
<link>https://www.coindesk.com</link>
<item><title><![CDATA[Bitcoin Climbs Past $100K as ETF Inflows Return]]></title>
<link>https://www.coindesk.com/markets/2026/11/28/bitcoin-climbs</link>
<description><![CDATA[<p>BTC rose 3% on Friday &amp; ether followed.</p>]]></description>
<pubDate>Fri, 28 Nov 2026 10:00:00 +0000</pubDate><dc:creator><![CDATA[Reporter]]></dc:creator>
<media:content medium="image" url="https://www.coindesk.com/x.png"/></item>
<item><title><![CDATA[Solana Developers Ship Upgrade]]></title>
<link>https://www.coindesk.com/tech/2026/11/28/solana-upgrade</link>
<description><![CDATA[Short summary.]]></description><pubDate>Fri, 28 Nov 2026 09:00:00 +0000</pubDate></item>
</channel></rss>"""

COINTELEGRAPH = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel><title>Cointelegraph.com News</title><link>https://cointelegraph.com</link>
<item><title><![CDATA[XRP price eyes breakout as Ripple wins ruling]]></title>
<link>https://cointelegraph.com/news/xrp-price-eyes-breakout</link>
<description><![CDATA[<p style="float:right; margin:0 0 10px 15px; width:240px;"><img src="https://images.cointelegraph.com/a.jpg"></p><p>XRP rallied after the court decision.</p>]]></description>
<pubDate>Fri, 28 Nov 2026 08:30:00 +0000</pubDate><category><![CDATA[XRP]]></category></item>
</channel></rss>"""

DECRYPT = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"
 xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:wfw="http://wellformedweb.org/CommentAPI/"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:atom="http://www.w3.org/2005/Atom"
 xmlns:sy="http://purl.org/rss/1.0/modules/syndication/" xmlns:slash="http://purl.org/rss/1.0/modules/slash/">
<channel><title>Decrypt</title><atom:link href="https://decrypt.co/feed" rel="self" type="application/rss+xml" />
<item><title>Dogecoin Jumps 10% on Meme Revival</title><link>https://decrypt.co/1/dogecoin-jumps</link>
<dc:creator><![CDATA[Writer]]></dc:creator><pubDate>Fri, 28 Nov 2026 07:00:00 +0000</pubDate>
<description><![CDATA[DOGE &#8217;s rally continued.]]></description>
<content:encoded><![CDATA[<p>Long body.</p>]]></content:encoded></item>
</channel></rss>"""

BILLION_LAUGHS = """<?xml version="1.0"?>
<!DOCTYPE lolz [
 <!ENTITY lol "lol">
 <!ENTITY lol1 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
 <!ENTITY lol2 "&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;&lol1;">
 <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
 <!ENTITY lol4 "&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;">
 <!ENTITY lol5 "&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;&lol4;">
 <!ENTITY lol6 "&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;&lol5;">
 <!ENTITY lol7 "&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;&lol6;">
 <!ENTITY lol8 "&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;&lol7;">
 <!ENTITY lol9 "&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;&lol8;">
]>
<rss version="2.0"><channel><item><title>&lol9;</title><link>https://x/1</link></item></channel></rss>"""

XXE = """<?xml version="1.0"?>
<!DOCTYPE rss [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>
<rss version="2.0"><channel><item><title>Bitcoin &xxe;</title><link>https://x/2</link></item></channel></rss>"""


def rss(*items: tuple[str, str], extra: str = "") -> str:
    body = "".join(f"<item><title>{t}</title><link>https://example.test/{i}</link><description>{d}</description>"
                   f"<pubDate>Fri, 28 Nov 2026 10:00:00 +0000</pubDate></item>" for i, (t, d) in enumerate(items))
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>t</title>{body}</channel></rss>{extra}'


def run_news(bodies: dict[str, object], timeout: float = 10.0):
    """bodies maps feed URL -> XML text or an Exception to raise. Missing URLs return an empty body."""
    store = MarketStore(["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT"])
    feed = ContextFeed(store, None)  # type: ignore[arg-type]

    async def fake_get(url, *, as_json):
        assert not as_json
        b = bodies.get(url, "")
        if isinstance(b, BaseException):
            raise b
        return b

    feed._get = fake_get  # type: ignore[method-assign]

    async def main():
        await asyncio.wait_for(feed.news(), timeout=timeout)

    asyncio.run(main())
    return store.context["news"], list(store.data_errors)


def _by_source(news, source):
    return [n for n in news if n["source"] == source]


# ---------------------------------------------------------------- valid feeds still parse
def test_three_real_feed_shapes_parse():
    news, errors = run_news({RSS_FEEDS["CoinDesk"]: COINDESK, RSS_FEEDS["Cointelegraph"]: COINTELEGRAPH,
                             RSS_FEEDS["Decrypt"]: DECRYPT})
    assert errors == []
    cd = _by_source(news, "CoinDesk")
    assert sorted(n["title"] for n in cd) == ["Bitcoin Climbs Past $100K as ETF Inflows Return", "Solana Developers Ship Upgrade"]
    btc = next(n for n in cd if n["title"].startswith("Bitcoin"))
    assert btc["summary"] == "BTC rose 3% on Friday & ether followed."
    assert "BTCUSDT" in btc["symbols"] and btc["market_wide"] is True
    assert btc["published_at"] == "2026-11-28T10:00:00Z"
    ct = _by_source(news, "Cointelegraph")
    assert len(ct) == 1 and ct[0]["summary"] == "XRP rallied after the court decision." and "XRPUSDT" in ct[0]["symbols"]
    dc = _by_source(news, "Decrypt")
    assert len(dc) == 1 and dc[0]["title"] == "Dogecoin Jumps 10% on Meme Revival" and "DOGEUSDT" in dc[0]["symbols"]
    assert dc[0]["summary"] == "DOGE ’s rally continued."


def test_real_feed_fixtures_have_no_dtd():
    for body in (COINDESK, COINTELEGRAPH, DECRYPT):
        assert "<!doctype" not in body.lower() and "<!entity" not in body.lower()


# ---------------------------------------------------------------- DTD refused
@pytest.mark.parametrize("body", [
    BILLION_LAUGHS,
    XXE,
    BILLION_LAUGHS.replace("DOCTYPE", "doctype"),
    BILLION_LAUGHS.replace("DOCTYPE", "DocType"),
    '<?xml version="1.0"?><!DOCTYPE rss><rss version="2.0"><channel><item><title>Bitcoin ok</title><link>https://x/3</link></item></channel></rss>',
    '<?xml version="1.0"?><!doctype rss SYSTEM "http://example.test/rss.dtd"><rss version="2.0"><channel><item><title>Bitcoin</title></item></channel></rss>',
    '<?xml version="1.0"?><!DOCTYPE rss PUBLIC "-//x//EN" "x.dtd"><rss version="2.0"><channel><item><title>Bitcoin</title></item></channel></rss>',
])
def test_dtd_bearing_feed_yields_no_items_and_no_exception(body):
    news, errors = run_news({URLS[0]: body}, timeout=5.0)
    assert _by_source(news, SOURCES[0]) == []
    assert any(e["source"] == f"news:{SOURCES[0]}" for e in errors)


def test_dtd_feed_does_not_block_other_feeds():
    news, _ = run_news({URLS[0]: BILLION_LAUGHS, URLS[1]: COINTELEGRAPH})
    assert _by_source(news, SOURCES[0]) == []
    assert len(_by_source(news, SOURCES[1])) == 1


def test_dtd_check_happens_before_parse(monkeypatch):
    calls = []
    real = ctx.ET.fromstring

    def spy(data, *a, **k):
        calls.append(data)
        return real(data, *a, **k)

    monkeypatch.setattr(ctx.ET, "fromstring", spy)
    run_news({URLS[0]: XXE, URLS[1]: BILLION_LAUGHS, URLS[2]: COINDESK.replace("<?xml", "<!DOCTYPE rss><?xml", 1)})
    assert calls == []  # every body carried a DOCTYPE, so the parser was never reached


# ---------------------------------------------------------------- size limit
def _padded(target_bytes: int) -> str:
    base = rss(("Bitcoin padded", "x"))
    pad = target_bytes - len(base.encode("utf-8"))
    assert pad > 0
    return base + " " * pad  # whitespace after the root element is well-formed


def test_max_feed_bytes_is_2_mib():
    assert ctx.MAX_FEED_BYTES == MIB2


def test_exactly_2_mib_is_parsed():
    body = _padded(MIB2)
    assert len(body.encode("utf-8")) == MIB2
    news, _ = run_news({URLS[0]: body})
    assert [n["title"] for n in _by_source(news, SOURCES[0])] == ["Bitcoin padded"]


def test_2_mib_plus_one_byte_is_rejected():
    body = _padded(MIB2 + 1)
    assert len(body.encode("utf-8")) == MIB2 + 1
    news, errors = run_news({URLS[0]: body})
    assert _by_source(news, SOURCES[0]) == []
    assert any(e["source"] == f"news:{SOURCES[0]}" for e in errors)


def test_size_limit_counts_utf8_bytes_not_chars():
    # fewer than 2 MiB characters, but more than 2 MiB once UTF-8 encoded (2 bytes per char)
    filler = "é" * (MIB2 // 2 + 10)
    body = rss(("Bitcoin multibyte", filler))
    assert len(body) < MIB2 < len(body.encode("utf-8"))
    news, _ = run_news({URLS[0]: body})
    assert _by_source(news, SOURCES[0]) == []


# ---------------------------------------------------------------- text cleaning
def test_clean_strips_control_chars_and_truncates():
    out = _clean("Bitcoin \x1b[31mred\x1b[0m\nnext\tline\x00\x07end", 160)
    assert not any(ord(c) < 0x20 for c in out)
    assert "\x1b" not in out and "\n" not in out
    assert out.startswith("Bitcoin") and "red" in out and "end" in out
    assert _clean(None, 160) == ""  # type: ignore[arg-type]
    assert len(_clean("a" * 1000, 160)) == 160
    assert len(_clean("b" * 1000, 400)) == 400


def test_feed_title_newlines_tabs_and_escaped_controls_are_stripped():
    # raw \x1b is not legal XML; it arrives HTML-escaped inside the text, newline/tab arrive raw
    title = "Bitcoin &amp;#27;[31mRED&amp;#27;[0m\nsecond\tline &amp;#10; &#9; end"
    news, errors = run_news({URLS[0]: rss((title, "sum\nmary\x09x"))})
    assert [e for e in errors if e["source"] == f"news:{SOURCES[0]}"] == []
    (item,) = _by_source(news, SOURCES[0])
    for field in ("title", "summary"):
        assert not any(ord(c) < 0x20 for c in item[field]), (field, item[field])
    assert "\x1b" not in item["title"]
    assert item["title"].startswith("Bitcoin") and "RED" in item["title"] and item["title"].endswith("end")


def test_raw_control_char_in_xml_skips_feed_without_exception():
    news, errors = run_news({URLS[0]: rss(("Bitcoin \x1b[31m", "x"))})
    assert _by_source(news, SOURCES[0]) == []
    assert any(e["source"] == f"news:{SOURCES[0]}" for e in errors)


def test_long_title_and_summary_are_capped():
    news, _ = run_news({URLS[0]: rss(("Bitcoin " + "t" * 1000, "s" * 1000))})
    (item,) = _by_source(news, SOURCES[0])
    assert len(item["title"]) <= 160
    assert len(item["summary"]) <= 400


def test_long_html_summary_cap_applies_after_tag_strip():
    desc = "&lt;p&gt;" + "word " * 300 + "&lt;/p&gt;"
    news, _ = run_news({URLS[0]: rss(("Bitcoin html", desc))})
    (item,) = _by_source(news, SOURCES[0])
    assert "<p>" not in item["summary"] and len(item["summary"]) <= 400


# ---------------------------------------------------------------- degenerate bodies
@pytest.mark.parametrize("body", ["", "   ", "not xml at all", "<rss>", "<html><body>blocked</body></html>"])
def test_empty_or_garbage_body_yields_no_items(body):
    news, _ = run_news({u: body for u in URLS})
    assert news == []


def test_fetch_error_is_recorded_not_raised():
    news, errors = run_news({URLS[0]: RuntimeError("boom"), URLS[1]: COINTELEGRAPH})
    assert _by_source(news, SOURCES[0]) == [] and len(_by_source(news, SOURCES[1])) == 1
    assert any(e["source"] == f"news:{SOURCES[0]}" for e in errors)
