"""arXiv API source — fetch latest papers by category."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime
from time import mktime

import feedparser
import httpx
from bs4 import BeautifulSoup

from mimir.models import EntryType, RawEntry

log = logging.getLogger(__name__)

ARXIV_API = "http://export.arxiv.org/api/query"
_HTML_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_ARXIV_ID_RE = re.compile(
    r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z\-]+/[0-9]{7}(?:v\d+)?)"
)

ARXIV_API_DELAY = 3.0
_RETRY_WAIT = (5.0, 15.0, 30.0, 60.0)
FULLTEXT_BUDGET = 12000
_SECTION_CAP = 3500
_SKIP_SECTIONS = re.compile(r"^(references|bibliography|acknowledg|appendix|supplementary)", re.I)
_KEY_SECTIONS = re.compile(
    r"experiment|evaluation|result|benchmark|ablation|conclusion|limitation|discussion"
    r"|introduction|motivation|method|approach|architecture|framework|design",
    re.I,
)


def _strip_html(text: str) -> str:
    return _WS_RE.sub(" ", _HTML_RE.sub(" ", text)).strip()


def _parse_date(item) -> datetime:
    parsed = getattr(item, "published_parsed", None) or getattr(item, "updated_parsed", None)
    if parsed:
        try:
            return datetime.fromtimestamp(mktime(parsed), tz=UTC)
        except (ValueError, OSError, OverflowError):
            pass
    return datetime.now(UTC)


def _retry_after(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return min(float(raw), 120.0)
    except ValueError:
        return None


async def _get(client: httpx.AsyncClient, url: str, *, retries: int = 5, **kwargs) -> str | None:
    for attempt in range(retries):
        try:
            resp = await client.get(url, timeout=30.0, follow_redirects=True, **kwargs)
            if resp.status_code == 429 and attempt < retries - 1:
                wait = _retry_after(resp) or _RETRY_WAIT[min(attempt, len(_RETRY_WAIT) - 1)]
                log.warning("arXiv rate limited (429); retrying in %.0fs", wait)
                await asyncio.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.text
        except httpx.HTTPError as exc:
            if attempt == retries - 1:
                log.warning("GET %s failed: %s", url[:80], exc)
                return None
            await asyncio.sleep(min(_RETRY_WAIT[min(attempt, len(_RETRY_WAIT) - 1)], 30.0))
    return None


def _parse(content: str, source_tag: str) -> list[RawEntry]:
    feed = feedparser.parse(content)
    entries: list[RawEntry] = []
    for item in feed.entries:
        link = (item.get("link") or "").strip()
        title = (item.get("title") or "").strip()
        if not link or not title:
            continue
        summary = _strip_html(item.get("summary", "") or "")
        author = (item.get("author") or "").strip()
        entries.append(RawEntry(
            title=title,
            link=link,
            summary=summary,
            extra={"authors": author},
            published=_parse_date(item),
            source=source_tag,
            entry_type=EntryType.PAPER,
        ))
    log.info("arxiv [%s]: %d entries", source_tag, len(entries))
    return entries


def arxiv_id(link: str) -> str | None:
    match = _ARXIV_ID_RE.search(link or "")
    return match.group(1) if match else None


def normalize_id(paper_id: str) -> str:
    return re.sub(r"v\d+$", "", paper_id)


async def fetch_abstracts(
    ids: list[str], *, client: httpx.AsyncClient, batch: int = 50, delay: float = ARXIV_API_DELAY,
) -> dict[str, str]:
    """Look up abstracts by arXiv id; ids arXiv no longer resolves are omitted."""
    unique = list(dict.fromkeys(i for i in ids if i))
    out: dict[str, str] = {}
    chunks = [unique[i : i + batch] for i in range(0, len(unique), batch)]
    for index, chunk in enumerate(chunks):
        if index and delay:
            # arXiv asks for ~3s between API calls; bursts get 429ed.
            await asyncio.sleep(delay)
        body = await _get(client, ARXIV_API, params={
            "id_list": ",".join(chunk),
            "max_results": str(len(chunk)),
        })
        if body is None:
            log.warning("abstract lookup failed for %d ids (batch %d/%d)", len(chunk), index + 1, len(chunks))
            continue
        for item in feedparser.parse(body).entries:
            paper_id = arxiv_id(item.get("link") or item.get("id") or "")
            if not paper_id:
                continue
            summary = _strip_html(item.get("summary", "") or "")
            if summary:
                out[normalize_id(paper_id)] = summary
    return out


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = head.rfind(". ")
    return head[: cut + 1] if cut > limit * 0.6 else head


def _extract_sections(html: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup.body
    if root is None:
        return []
    for sel in (".ltx_bibliography", "#bibliography", ".ltx_page_footer", ".ltx_dates"):
        for tag in root.select(sel):
            tag.decompose()
    # MathML text extraction duplicates symbols; the alttext is the clean source.
    for math in root.find_all("math"):
        math.replace_with(str(math.get("alttext") or ""))
    for tag in root.select("figure, table"):
        tag.decompose()

    sections = root.select("section.ltx_section") or root.select("section")
    if not sections:
        text = _WS_RE.sub(" ", root.get_text(" ", strip=True))
        return [("", text)] if text else []

    out: list[tuple[str, str]] = []
    for sec in sections:
        if sec.find_parent("section") is not None:
            continue
        heading = sec.find(["h2", "h3", "h4"])
        title = _WS_RE.sub(" ", heading.get_text(" ", strip=True)) if heading else ""
        body = _WS_RE.sub(" ", sec.get_text(" ", strip=True))
        if title and body.startswith(title):
            body = body[len(title):].strip()
        if _SKIP_SECTIONS.match(title) or len(body) < 20:
            continue
        out.append((title, body))
    return out


def fulltext_from_html(html: str, *, budget: int = FULLTEXT_BUDGET) -> str:
    sections = _extract_sections(html)
    key = [s for s in sections if s[0] and _KEY_SECTIONS.search(s[0])]
    selected = key or sections

    parts: list[str] = []
    used = 0
    for title, body in selected:
        chunk = f"## {title}\n{_clip(body, _SECTION_CAP)}" if title else _clip(body, _SECTION_CAP)
        remaining = budget - used
        if remaining < 200:
            break
        if len(chunk) > remaining:
            chunk = _clip(chunk, remaining)
        parts.append(chunk)
        used += len(chunk) + 2
    return "\n\n".join(parts)


async def fetch_paper_text(link: str, *, client: httpx.AsyncClient, budget: int = FULLTEXT_BUDGET) -> str:
    paper_id = arxiv_id(link)
    if not paper_id:
        return ""
    url = f"https://arxiv.org/html/{paper_id}"
    try:
        resp = await client.get(url, timeout=20.0, follow_redirects=True)
    except httpx.HTTPError as exc:
        log.debug("fulltext fetch failed for %s: %s", paper_id, exc)
        return ""
    # HTML versions only exist for recent papers; older ones fall back to the abstract.
    if resp.status_code != 200:
        log.debug("fulltext unavailable for %s: HTTP %s", paper_id, resp.status_code)
        return ""
    return fulltext_from_html(resp.text, budget=budget)


async def fetch_arxiv(
    categories: list[str],
    max_results: int = 50,
    *,
    client: httpx.AsyncClient,
) -> list[RawEntry]:
    query = " OR ".join(f"cat:{c}" for c in categories)
    body = await _get(client, ARXIV_API, params={
        "search_query": query,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "max_results": str(max_results),
    })
    if body is None:
        return []
    cats_short = ",".join(c.split(".")[-1][:4] for c in categories[:3])
    return _parse(body, f"arxiv:{cats_short}")
