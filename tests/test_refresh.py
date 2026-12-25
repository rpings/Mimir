"""Refreshing existing paper summaries — selection, generation, and safe writes."""

from __future__ import annotations

from datetime import UTC, date, datetime

from mimir.models import EnrichedEntry
from mimir.refresh import apply_refresh, select_paper_pages, summarize_pages


def _page(
    pid: str,
    *,
    name: str = "A Paper",
    kind: str = "📄 论文",
    link: str = "https://arxiv.org/abs/2606.12345",
    collected: str | None = "2026-12-20",
    published: str | None = "2026-12-19",
    topic: str = "AI Agent",
    headline: str = "",
    authors: str = "A. Author",
) -> dict:
    props: dict = {
        "Name": {"type": "title", "title": [{"plain_text": name}]},
        "Type": {"type": "select", "select": {"name": kind}},
        "Link": {"type": "url", "url": link},
        "Topic": {"type": "select", "select": {"name": topic}},
        "Authors": {"type": "rich_text", "rich_text": [{"plain_text": authors}]},
        "Headline": {"type": "rich_text", "rich_text": [{"plain_text": headline}] if headline else []},
    }
    if collected:
        props["Collected"] = {"type": "date", "date": {"start": collected}}
    if published:
        props["Published"] = {"type": "date", "date": {"start": published}}
    return {"id": pid, "properties": props}


def test_select_filters_type_arxiv_window_topic_and_refreshed():
    pages = [
        _page("keep"),
        _page("before", collected="2026-11-01", published="2026-11-01"),
        _page("after", collected="2026-12-31", published="2026-12-31"),
        _page("repo", kind="🛠️ 项目"),
        _page("not-arxiv", link="https://example.com/paper"),
        _page("wrong-topic", topic="安全与对齐"),
        _page("already", headline="已有标题"),
    ]

    selected = select_paper_pages(
        pages, since=date(2026, 11, 25), until=date(2026, 12, 30), topic="AI Agent",
    )
    assert [p["id"] for p in selected] == ["keep"]

    with_refreshed = select_paper_pages(
        pages, since=date(2026, 11, 25), until=date(2026, 12, 30), topic="AI Agent",
        skip_refreshed=False,
    )
    assert [p["id"] for p in with_refreshed] == ["keep", "already"]


def test_select_sorts_newest_collected_first_and_applies_limit():
    pages = [
        _page("older", collected="2026-12-21", published="2026-12-21"),
        _page("newest", collected="2026-12-23", published="2026-12-20"),
        _page("middle", collected="2026-12-22", published="2026-12-22"),
    ]

    selected = select_paper_pages(pages, since=date(2026, 12, 1), limit=2)

    assert [p["id"] for p in selected] == ["newest", "middle"]


def test_select_falls_back_to_published_when_collected_is_missing():
    pages = [
        _page("no-collected", collected=None, published="2026-12-10"),
        _page("no-dates", collected=None, published=None),
    ]

    selected = select_paper_pages(pages, since=date(2026, 12, 1))

    assert [p["id"] for p in selected] == ["no-collected"]


class _FakeEnricher:
    def __init__(self, captured: list):
        self._captured = captured

    async def process(self, entry, *, client=None):
        self._captured.append(entry)
        return EnrichedEntry(
            title=entry.title,
            link=entry.link,
            summary=entry.summary,
            published=entry.published,
            source=entry.source,
            entry_type=entry.entry_type,
            topic="ai_agent",
            priority="high",
            headline="新标题",
            overview="新摘要。",
            points=["要点一。"],
            significance="谁用得上。",
        )


async def test_summarize_pages_skips_missing_abstracts(monkeypatch):
    import mimir.refresh as refresh_mod

    pages = [
        _page("p1", name="Paper One", link="https://arxiv.org/abs/2606.00001"),
        _page("p2", name="Paper Two", link="https://arxiv.org/abs/2606.00002"),
    ]

    async def fake_abstracts(ids, *, client, batch=50):
        return {"2606.00001": "Abstract one."}

    monkeypatch.setattr(refresh_mod, "fetch_abstracts", fake_abstracts)
    captured = []
    results = await summarize_pages(pages, _FakeEnricher(captured), client=None)

    assert [page["id"] for page, _ in results] == ["p1"]
    assert len(captured) == 1
    raw = captured[0]
    assert raw.title == "Paper One"
    assert raw.summary == "Abstract one."
    assert raw.source == "arxiv"
    assert raw.extra["authors"] == "A. Author"
    assert raw.published == datetime(2026, 12, 19, tzinfo=UTC)


def test_apply_refresh_writes_blocks_before_headline(monkeypatch):
    import mimir.notion as notion_mod

    calls: list[tuple] = []

    class _Children:
        def list(self, page_id, **kwargs):
            calls.append(("list", page_id))
            return {"results": [{"id": "old-block"}], "next_cursor": None}

        def append(self, page_id, children):
            calls.append(("append", page_id, children))

    class _Blocks:
        children = _Children()

        def delete(self, block_id):
            calls.append(("delete", block_id))

    class _Pages:
        def update(self, page_id, properties):
            calls.append(("update", page_id, properties))

    class _Client:
        blocks = _Blocks()
        pages = _Pages()

    class _Store:
        client = _Client()

        def _rate_limit(self):
            pass

    enriched = EnrichedEntry(
        title="Paper", link="https://arxiv.org/abs/2606.12345", summary="Abstract.",
        published=datetime(2026, 12, 24, tzinfo=UTC), source="arxiv",
        entry_type=notion_mod.EntryType.PAPER, topic="ai_agent",
        headline="新标题", overview="新摘要。", points=["要点。"], significance="用得上。",
    )
    written = apply_refresh(_Store(), [({"id": "page-1"}, enriched)])

    assert written == 1
    assert [call[0] for call in calls] == ["list", "delete", "append", "update"]
    assert calls[1] == ("delete", "old-block")
    appended = calls[2][2]
    assert appended[0]["type"] == "callout"
    update_props = calls[3][2]
    assert set(update_props) == {"Overview", "Headline", "Innovation", "Significance"}
    assert update_props["Headline"]["rich_text"][0]["text"]["content"] == "新标题"
