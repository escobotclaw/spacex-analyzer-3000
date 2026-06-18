#!/usr/bin/env python3
"""SpaceX Analyzer 3000.

A tiny public-data research CLI for SpaceX / "SPCX"-style queries.

Important truth-in-labeling note:
- SpaceX is a private company.
- A public ticker labeled "SPCX" is not a verified exchange listing for SpaceX.
- This tool therefore does two things:
  1) pulls public company context and recent headlines,
  2) clearly warns when a real public stock quote is not confirmed.

The goal is a concise, useful research snapshot rather than fake precision.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import re
import statistics
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
)

POSITIVE_WORDS = {
    "beat",
    "beats",
    "bull",
    "bullish",
    "expand",
    "expands",
    "growth",
    "improve",
    "launch",
    "momentum",
    "profit",
    "record",
    "strong",
    "up",
    "upgrade",
    "win",
    "wins",
}

NEGATIVE_WORDS = {
    "bear",
    "bearish",
    "concern",
    "concerns",
    "delay",
    "delays",
    "down",
    "investigation",
    "lawsuit",
    "loss",
    "losses",
    "miss",
    "misses",
    "risk",
    "risks",
    "volatile",
    "weak",
    "weakness",
}

THEMES: Dict[str, Sequence[str]] = {
    "launch cadence": ("launch", "rocket", "mission", "orbital", "booster", "flight"),
    "Starlink": ("starlink", "satellite", "internet", "broadband"),
    "valuation / IPO": ("valuation", "ipo", "secondary", "share sale", "tender", "listing"),
    "regulatory / legal": ("faa", "nasa", "regulator", "regulatory", "lawsuit", "investigation"),
    "execution risk": ("delay", "explosion", "failure", "scrub", "grounded", "pause"),
}


@dataclass
class NewsItem:
    title: str
    source: str
    published: str
    url: str
    summary: str = ""


@dataclass
class Analysis:
    query: str
    normalized_query: str
    display_name: str
    public_listing_confirmed: bool
    source_label: str
    company_summary: str
    quote_note: str
    headline_sentiment: float
    theme_counts: List[Tuple[str, int]]
    verdict: str
    notes: List[str]
    headlines: List[NewsItem]
    generated_at: str


def http_get(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_get_text(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 20) -> str:
    return http_get(url, headers=headers, timeout=timeout).decode("utf-8", errors="replace")


def http_get_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 20) -> Any:
    return json.loads(http_get_text(url, headers=headers, timeout=timeout))


def normalize_query(query: str) -> str:
    return re.sub(r"\s+", " ", query.strip())


def looks_like_ticker(query: str) -> bool:
    q = query.strip().upper()
    return bool(re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", q))


def slugify_symbol(query: str) -> Optional[str]:
    q = query.strip().upper()
    return q if looks_like_ticker(q) else None


def fetch_wikipedia_summary(title: str) -> Tuple[str, str]:
    url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "%20"))
    payload = http_get_json(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    description = str(payload.get("description") or "").strip()
    extract = str(payload.get("extract") or "").strip()
    summary = extract or description or "No summary available."
    return description, summary


def fetch_google_news(query: str, limit: int = 8) -> List[NewsItem]:
    q = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    xml_bytes = http_get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml"})
    root = ET.fromstring(xml_bytes)
    channel = root.find("channel")
    if channel is None:
        return []
    items: List[NewsItem] = []
    for item in channel.findall("item")[:limit]:
        title = (item.findtext("title") or "").strip()
        source = (item.findtext("source") or "Google News").strip()
        published = (item.findtext("pubDate") or "").strip()
        url = (item.findtext("link") or "").strip()
        summary = (item.findtext("description") or "").strip()
        items.append(NewsItem(title=title, source=source, published=published, url=url, summary=summary))
    return items


def score_text(text: str) -> float:
    words = re.findall(r"[a-zA-Z']+", text.lower())
    if not words:
        return 0.0
    pos = sum(1 for w in words if w in POSITIVE_WORDS)
    neg = sum(1 for w in words if w in NEGATIVE_WORDS)
    return (pos - neg) / max(len(words), 1) * 20.0


def average_sentiment(items: Sequence[NewsItem]) -> float:
    if not items:
        return 0.0
    return statistics.mean(score_text(f"{item.title} {item.summary}") for item in items)


def theme_breakdown(items: Sequence[NewsItem]) -> List[Tuple[str, int]]:
    if not items:
        return []
    counts = Counter()
    for item in items:
        text = f"{item.title} {item.summary}".lower()
        for theme, keywords in THEMES.items():
            if any(keyword in text for keyword in keywords):
                counts[theme] += 1
    return counts.most_common()


def fetch_yahoo_quote_title(symbol: str) -> Optional[str]:
    url = f"https://finance.yahoo.com/quote/{urllib.parse.quote(symbol)}/"
    try:
        html = http_get_text(url, headers={"User-Agent": USER_AGENT}, timeout=20)
    except Exception:
        return None
    match = re.search(r"<title>(.*?)</title>", html, flags=re.I | re.S)
    if not match:
        return None
    title = re.sub(r"\s+", " ", match.group(1)).strip()
    return title or None


def build_quote_note(symbol: Optional[str]) -> Tuple[bool, str, List[str]]:
    notes: List[str] = []
    if not symbol:
        return False, "No ticker-like symbol supplied; treating this as company research, not a stock quote.", notes

    title = fetch_yahoo_quote_title(symbol)
    if not title:
        return False, f"Could not verify a live quote page for {symbol}; treating it as an unconfirmed public label.", notes

    if "SpaceX" in title or "Space Exploration Technologies" in title:
        notes.append(f"Yahoo Finance title seen: {title}")
        return True, (
            f"Yahoo Finance labels {symbol} as a SpaceX-related page, but SpaceX is still a private company and the label is not a verified exchange listing."
        ), notes

    notes.append(f"Yahoo Finance title seen: {title}")
    return False, (
        f"Yahoo Finance does not clearly identify {symbol} as SpaceX, so this should not be treated as a confirmed SpaceX stock quote."
    ), notes


def infer_verdict(sentiment: float, theme_counts: List[Tuple[str, int]], public_listing_confirmed: bool) -> str:
    valuation_theme_hits = dict(theme_counts).get("valuation / IPO", 0)
    risk_theme_hits = dict(theme_counts).get("regulatory / legal", 0) + dict(theme_counts).get("execution risk", 0)

    if not public_listing_confirmed:
        if valuation_theme_hits and sentiment >= -0.5:
            return "Speculative watchlist: private-company upside remains plausible, but no verified public stock exists."
        if risk_theme_hits > valuation_theme_hits:
            return "Caution: private-company execution and regulatory risk dominate the public narrative."
        return "Watchlist only: SpaceX is private, so treat public chatter as research rather than a tradable equity quote."

    if sentiment >= 1.0 and valuation_theme_hits >= risk_theme_hits:
        return "Constructive, but still high-risk."
    if sentiment <= -1.0 or risk_theme_hits > valuation_theme_hits:
        return "Mixed to cautious."
    return "Neutral to mixed."


def analyze(query: str, news_limit: int = 8) -> Analysis:
    normalized = normalize_query(query)
    symbol = slugify_symbol(normalized)
    display_name = "SpaceX" if normalized.upper() in {"SPCX", "SPACEX"} else normalized

    notes: List[str] = []
    if symbol and symbol != "SPACEX":
        notes.append(f"Ticker-like input detected: {symbol}")
    else:
        notes.append("Treating input as a company research query.")

    description, company_summary = fetch_wikipedia_summary("SpaceX")
    notes.append(f"Wikipedia source: {description or 'SpaceX'}")

    # Fetch a couple of headline buckets and dedupe them.
    headline_queries = [
        "SpaceX",
        "SpaceX valuation",
        "SpaceX IPO",
    ]
    if normalized and normalized not in {"SpaceX", "SPACEX", "SPCX"}:
        headline_queries.insert(0, normalized)

    combined: List[NewsItem] = []
    seen = set()
    for q in headline_queries:
        try:
            for item in fetch_google_news(q, limit=news_limit):
                key = (item.title, item.url)
                if key in seen:
                    continue
                seen.add(key)
                combined.append(item)
        except Exception as exc:
            notes.append(f"News fetch failed for '{q}': {exc}")

    sentiment = average_sentiment(combined)
    themes = theme_breakdown(combined)
    public_listing_confirmed, quote_note, quote_notes = build_quote_note(symbol)
    notes.extend(quote_notes)
    verdict = infer_verdict(sentiment, themes, public_listing_confirmed)

    generated_at = dt.datetime.now(dt.timezone.utc).isoformat()
    return Analysis(
        query=query,
        normalized_query=normalized,
        display_name=display_name,
        public_listing_confirmed=public_listing_confirmed,
        source_label="SpaceX public information + news",
        company_summary=company_summary,
        quote_note=quote_note,
        headline_sentiment=sentiment,
        theme_counts=themes,
        verdict=verdict,
        notes=notes,
        headlines=combined[: max(5, news_limit)],
        generated_at=generated_at,
    )


def fmt_theme_counts(theme_counts: List[Tuple[str, int]]) -> str:
    if not theme_counts:
        return "None"
    return ", ".join(f"{theme} ({count})" for theme, count in theme_counts[:4])


def render_text(report: Analysis) -> str:
    lines: List[str] = []
    lines.append("SpaceX Analyzer 3000")
    lines.append(f"Generated: {report.generated_at}")
    lines.append(f"Query: {report.query}")
    lines.append(f"Company: {report.display_name}")
    lines.append(f"Source set: {report.source_label}")
    lines.append("")
    lines.append(f"Verdict: {report.verdict}")
    lines.append(f"Headline sentiment: {report.headline_sentiment:.2f}")
    lines.append(f"Theme pulse: {fmt_theme_counts(report.theme_counts)}")
    lines.append("")
    lines.append("Public market note")
    lines.append(f"- {report.quote_note}")
    lines.append("")
    lines.append("Company snapshot")
    lines.append(f"- {report.company_summary}")
    lines.append("")
    lines.append("Notes")
    for note in report.notes:
        lines.append(f"- {note}")
    lines.append("")
    lines.append("Top headlines")
    if report.headlines:
        for item in report.headlines[:5]:
            lines.append(f"- {item.title} | {item.source} | {item.published}")
    else:
        lines.append("- No recent headlines found")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="SpaceX Analyzer 3000: concise public-data research for SpaceX / SPCX-style queries.")
    parser.add_argument("query", nargs="?", default="SPCX", help="Query to research, default: SPCX")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text")
    parser.add_argument("--news-limit", type=int, default=8, help="Headlines to pull per query bucket")
    args = parser.parse_args(argv)

    report = analyze(args.query, news_limit=max(1, args.news_limit))
    if args.json:
        print(json.dumps(dataclasses.asdict(report), indent=2, ensure_ascii=False, default=str))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
