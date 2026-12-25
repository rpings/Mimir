"""Re-summarize existing papers with the current prompt (headline + summary + points).

Rows written by the old prompt have no ``Headline`` property, so they are picked
up automatically; a row refreshed twice is skipped unless ``--force`` is given.
It prints the new summaries by default and only writes to the live Entries
database with ``--apply`` (which asks for confirmation unless ``--yes``).

    python scripts/refresh_paper_summaries.py                       # preview 10 from past 30 days
    python scripts/refresh_paper_summaries.py --limit 30
    python scripts/refresh_paper_summaries.py --since 2026-11-25 --limit 0 --apply --yes
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from datetime import date, timedelta

import httpx

from mimir import config as config_module
from mimir.enrich import Enricher
from mimir.notion import NotionStore, repair_database
from mimir.periods import cst_today
from mimir.refresh import (
    apply_refresh,
    fetch_all_pages,
    select_paper_pages,
    summarize_pages,
)

log = logging.getLogger("refresh_paper_summaries")


def _row_count(value: str) -> int:
    count = int(value)
    if count < 0:
        raise argparse.ArgumentTypeError(f"must be 0 or more (0 = all), got {count}")
    return count


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {value!r}") from exc


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--config", default="mimir.toml", help="config file path")
    parser.add_argument(
        "--since", type=_day, default=cst_today() - timedelta(days=30),
        help="include rows collected on or after this day (default: 30 days ago)",
    )
    parser.add_argument("--until", type=_day, default=None, help="include rows collected up to this day")
    parser.add_argument("--topic", default=None, help="only rows whose Topic select matches exactly")
    parser.add_argument("--limit", type=_row_count, default=10, help="stop after N rows (0 = all)")
    parser.add_argument("--force", action="store_true", help="re-summarize rows that already have a Headline")
    parser.add_argument("--apply", action="store_true", help="write to Notion (default previews only)")
    parser.add_argument("--yes", action="store_true", help="confirm --apply writes without asking")
    parser.add_argument("--concurrency", type=int, default=3, help="parallel LLM/fetch calls")
    return parser.parse_args(argv)


def _confirmed(count: int) -> bool:
    if not sys.stdin.isatty():
        log.error("--apply writes to the live database and needs confirming, but stdin "
                  "is not a terminal; pass --yes if that is really what you want")
        return False
    answer = input(f"Regenerate and write summaries for {count} papers in the live Entries database? [y/N] ")
    return answer.strip().lower() in ("y", "yes")


def _print_preview(page: dict, enriched) -> None:
    print("=" * 60)
    print(f"标题：{enriched.title[:90]}")
    print(f"标题句：{enriched.headline}")
    print(f"摘要：{enriched.overview}")
    for point in enriched.points:
        print(f" · {point}")
    print(f"谁用得上：{enriched.significance}")


async def _generate(pages, cfg, concurrency: int):
    enricher = Enricher(cfg.llm)
    async with httpx.AsyncClient() as client:
        return await summarize_pages(pages, enricher, client=client, concurrency=concurrency)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.concurrency < 1:
        log.error("--concurrency must be at least 1")
        return 1
    if args.since and args.until and args.until < args.since:
        log.error("--until is before --since")
        return 1

    cfg = config_module.load(args.config)
    store = NotionStore(cfg.notion.token, cfg.notion.entries_db_id)
    pages = fetch_all_pages(store)
    selected = select_paper_pages(
        pages,
        since=args.since,
        until=args.until,
        topic=args.topic,
        skip_refreshed=not args.force,
        limit=args.limit,
    )
    log.info("read %d rows; selected %d paper(s) to refresh", len(pages), len(selected))
    for page in selected[:5]:
        log.info("  e.g. %s", "".join(
            item.get("plain_text", "")
            for item in page.get("properties", {}).get("Name", {}).get("title", [])
        )[:70])
    if not selected:
        log.info("Nothing to refresh.")
        return 0

    if args.apply and not args.yes and not _confirmed(len(selected)):
        log.info("Aborted — nothing written.")
        return 0

    if args.apply:
        # The Headline property did not exist on databases created before this
        # prompt; updating a page with an unknown property fails otherwise.
        try:
            repaired = repair_database(cfg.notion.token, cfg.notion.entries_db_id)
        except Exception as exc:
            log.error("could not repair Entries schema: %s; nothing written", exc)
            return 1
        if not repaired:
            log.error("could not repair Entries schema (no data source found); nothing written")
            return 1

    started = time.monotonic()
    generated = written = 0
    for start in range(0, len(selected), 100):
        chunk = selected[start : start + 100]
        results = asyncio.run(_generate(chunk, cfg, args.concurrency))
        generated += len(results)
        if args.apply:
            written += apply_refresh(store, results)
            log.info(
                "progress %d/%d: generated %d, updated %d, elapsed %.0f s",
                min(start + len(chunk), len(selected)), len(selected),
                generated, written, time.monotonic() - started,
            )
        else:
            for page, enriched in results:
                _print_preview(page, enriched)

    if not args.apply:
        log.info("\nPreview only — nothing written. Re-run with --apply to write.")
        return 0

    log.info("updated %d/%d pages in Notion in %.0f s", written, len(selected), time.monotonic() - started)
    return 0 if written == len(selected) else 1


if __name__ == "__main__":
    sys.exit(main())
