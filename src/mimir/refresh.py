"""Re-summarize existing Notion paper rows with the current paper prompt."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, date, datetime
from typing import Any

import httpx

from mimir.enrich import Enricher
from mimir.models import EnrichedEntry, EntryType, RawEntry
from mimir.notion import NotionStore, entry_blocks, paper_summary_properties
from mimir.report import _pr, _tl, _tp
from mimir.sources.arxiv import arxiv_id, fetch_abstracts, normalize_id

log = logging.getLogger(__name__)


def _date_of(page: dict[str, Any], prop: str) -> date | None:
    value = _pr(page, prop)
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def is_paper(page: dict[str, Any]) -> bool:
    return "论文" in _tp(page)


def fetch_all_pages(store: NotionStore) -> list[dict[str, Any]]:
    ds_id = store._get_data_source_id()
    pages: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        store._rate_limit()
        params: dict[str, Any] = {"page_size": 100}
        if cursor:
            params["start_cursor"] = cursor
        resp = store.client.data_sources.query(ds_id, **params)
        pages.extend(resp.get("results", []))
        cursor = resp.get("next_cursor")
        if not cursor:
            return pages


def select_paper_pages(
    pages: list[dict[str, Any]],
    *,
    since: date | None = None,
    until: date | None = None,
    topic: str | None = None,
    skip_refreshed: bool = True,
    limit: int = 0,
) -> list[dict[str, Any]]:
    """Pick arXiv paper rows to refresh, newest collected first.

    ``skip_refreshed`` relies on ``Headline`` as the completion marker: rows
    written before this prompt existed have no Headline, and ``apply_refresh``
    writes it last so a half-written refresh is retried.
    """
    selected: list[dict[str, Any]] = []
    for page in pages:
        if not is_paper(page):
            continue
        if skip_refreshed and _pr(page, "Headline"):
            continue
        if topic and _pr(page, "Topic") != topic:
            continue
        if not arxiv_id(_pr(page, "Link")):
            continue
        if since is not None or until is not None:
            day = _date_of(page, "Collected") or _date_of(page, "Published")
            if day is None:
                continue
            if since is not None and day < since:
                continue
            if until is not None and day > until:
                continue
        selected.append(page)
    selected.sort(
        key=lambda p: (_date_of(p, "Collected") or date.min, _date_of(p, "Published") or date.min),
        reverse=True,
    )
    if limit > 0:
        selected = selected[:limit]
    return selected


def page_to_raw_entry(page: dict[str, Any], abstract: str) -> RawEntry:
    day = _date_of(page, "Published") or _date_of(page, "Collected") or date.today()
    return RawEntry(
        title=_tl(page),
        link=_pr(page, "Link"),
        summary=abstract,
        published=datetime(day.year, day.month, day.day, tzinfo=UTC),
        source="arxiv",
        entry_type=EntryType.PAPER,
        extra={"authors": _pr(page, "Authors")},
    )


async def summarize_pages(
    pages: list[dict[str, Any]],
    enricher: Enricher,
    *,
    client: httpx.AsyncClient,
    concurrency: int = 3,
) -> list[tuple[dict[str, Any], EnrichedEntry]]:
    ids = [arxiv_id(_pr(p, "Link")) or "" for p in pages]
    abstracts = await fetch_abstracts(ids, client=client) if pages else {}
    sem = asyncio.Semaphore(concurrency)
    results: list[tuple[dict[str, Any], EnrichedEntry]] = []
    done = 0

    async def one(page: dict[str, Any], paper_id: str) -> None:
        nonlocal done
        abstract = abstracts.get(normalize_id(paper_id), "")
        if not abstract:
            log.warning("no abstract for %s (%s); skipping", paper_id, _tl(page)[:50])
            done += 1
            return
        async with sem:
            try:
                entry = await enricher.process(page_to_raw_entry(page, abstract), client=client)
                results.append((page, entry))
            except Exception as exc:
                log.warning("refresh failed for %s: %s", paper_id, exc)
            finally:
                done += 1
                if done % 50 == 0:
                    log.info("summarized %d/%d", done, len(pages))

    await asyncio.gather(*(one(p, pid) for p, pid in zip(pages, ids, strict=True)))
    order = {id(p): i for i, p in enumerate(pages)}
    results.sort(key=lambda item: order[id(item[0])])
    return results


def replace_page_blocks(store: NotionStore, page_id: str, blocks: list[dict[str, Any]]) -> None:
    existing: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        store._rate_limit()
        params: dict[str, Any] = {"page_size": 100}
        if cursor:
            params["start_cursor"] = cursor
        resp = store.client.blocks.children.list(page_id, **params)
        existing.extend(resp.get("results", []))
        cursor = resp.get("next_cursor")
        if not cursor:
            break
    for block in existing:
        store._rate_limit()
        store.client.blocks.delete(block["id"])
    for start in range(0, len(blocks), 100):
        store._rate_limit()
        store.client.blocks.children.append(page_id, children=blocks[start : start + 100])


def apply_refresh(
    store: NotionStore, results: list[tuple[dict[str, Any], EnrichedEntry]],
) -> int:
    written = 0
    for page, enriched in results:
        try:
            # Blocks first, properties last: Headline is the marker that keeps a
            # rerun from skipping a page whose blocks were never replaced.
            replace_page_blocks(store, page["id"], entry_blocks(enriched))
            store._rate_limit()
            store.client.pages.update(
                page["id"], properties=paper_summary_properties(enriched),
            )
            written += 1
            if written % 50 == 0:
                log.info("updated %d/%d pages", written, len(results))
        except Exception as exc:
            log.warning("update failed for %s: %s", page["id"], exc)
    return written
