"""Notion payloads — paper cards get a headline+summary, pages get real blocks."""

from __future__ import annotations

from datetime import UTC, datetime

from mimir.models import EnrichedEntry, EntryType
from mimir.notion import (
    NotionStore,
    _entries_props,
    entry_blocks,
    paper_summary_properties,
)

HEADLINE = "滑落后清空旧对话，成功率升到 64%"
SUMMARY = "机器人滑落后旧对话会误导后续动作。作者用对照实验找出原因。"
ABSTRACT = "Original English abstract."


def _entry(**overrides) -> EnrichedEntry:
    base = dict(
        title="When Should Robot-Use Agents Forget?",
        link="https://arxiv.org/abs/2606.12345",
        summary=ABSTRACT,
        published=datetime(2026, 12, 24, tzinfo=UTC),
        source="arxiv:AI,CL",
        entry_type=EntryType.PAPER,
        topic="ai_agent",
        priority="high",
        headline=HEADLINE,
        overview=SUMMARY,
        points=["作者比较了保留和清空两种做法。", "纯视觉版本无需重新训练。"],
        significance="做长程机器人操作的团队适用。",
        authors="A. Author",
        venue="arXiv",
    )
    base.update(overrides)
    return EnrichedEntry(**base)


def _text(block: dict) -> str:
    payload = block.get(block["type"], {})
    return "".join(item.get("text", {}).get("content", "") for item in payload.get("rich_text", []))


def test_paper_summary_properties_only_touch_summary_fields():
    props = paper_summary_properties(_entry())

    assert set(props) == {"Overview", "Headline", "Innovation", "Significance"}
    assert props["Overview"]["rich_text"][0]["text"]["content"] == f"{HEADLINE}\n{SUMMARY}"
    assert props["Headline"]["rich_text"][0]["text"]["content"] == HEADLINE
    assert props["Innovation"]["rich_text"][0]["text"]["content"] == (
        "作者比较了保留和清空两种做法。\n纯视觉版本无需重新训练。"
    )
    assert props["Significance"]["rich_text"][0]["text"]["content"] == "做长程机器人操作的团队适用。"


def test_paper_summary_properties_omit_empty_headline():
    props = paper_summary_properties(_entry(headline=""))

    assert "Headline" not in props
    assert props["Overview"]["rich_text"][0]["text"]["content"] == SUMMARY


def test_paper_blocks_render_callout_bullets_meta_and_abstract():
    blocks = entry_blocks(_entry())

    assert [b["type"] for b in blocks] == [
        "callout",
        "heading_2",
        "bulleted_list_item",
        "bulleted_list_item",
        "heading_2",
        "paragraph",
        "divider",
        "paragraph",
        "toggle",
    ]

    callout = blocks[0]["callout"]
    assert callout["icon"] == {"type": "emoji", "emoji": "💡"}
    assert callout["rich_text"][0]["text"]["content"] == HEADLINE
    assert callout["rich_text"][0]["annotations"] == {"bold": True}
    assert _text(blocks[0]) == f"{HEADLINE}\n\n{SUMMARY}"

    assert _text(blocks[1]) == "关键细节"
    assert _text(blocks[2]) == "作者比较了保留和清空两种做法。"
    assert _text(blocks[3]) == "纯视觉版本无需重新训练。"
    assert _text(blocks[4]) == "谁用得上 / 局限"
    assert _text(blocks[5]) == "做长程机器人操作的团队适用。"

    meta = blocks[7]["paragraph"]["rich_text"]
    assert any("A. Author" in item["text"]["content"] for item in meta)
    assert any("2026-12-24" in item["text"]["content"] for item in meta)
    links = [item["text"]["link"]["url"] for item in meta if "link" in item["text"]]
    assert links == ["https://arxiv.org/abs/2606.12345"]

    assert _text(blocks[8]) == "英文摘要"
    child = blocks[8]["toggle"]["children"][0]
    assert child["type"] == "paragraph"
    assert _text(child) == ABSTRACT


def test_paper_blocks_never_show_markdown_markers():
    blocks = entry_blocks(_entry())
    rendered = "\n".join(_text(block) for block in blocks)

    assert HEADLINE in rendered
    assert SUMMARY in rendered
    assert "## 概述" not in rendered
    assert "## 创新点" not in rendered


def test_long_abstract_is_split_across_rich_text_items():
    abstract = "x" * 4500
    blocks = entry_blocks(_entry(summary=abstract))
    paragraph = blocks[-1]["toggle"]["children"][0]["paragraph"]

    items = paragraph["rich_text"]
    assert len(items) == 3
    assert all(len(item["text"]["content"]) <= 2000 for item in items)
    assert "".join(item["text"]["content"] for item in items) == abstract


def test_paper_blocks_fall_back_to_legacy_innovation_when_points_missing():
    blocks = entry_blocks(_entry(points=[], innovation="旧版的一行创新点。"))

    assert "关键细节" in [_text(b) for b in blocks if b["type"] == "heading_2"]
    bullet = next(b for b in blocks if b["type"] == "bulleted_list_item")
    assert _text(bullet) == "旧版的一行创新点。"


def test_repo_blocks_stay_a_single_paragraph():
    repo = _entry(
        entry_type=EntryType.REPO,
        use_case="适合做本地推理。",
        overview="",
        headline="",
        points=[],
        significance="",
        summary="",
    )

    blocks = entry_blocks(repo)

    assert [b["type"] for b in blocks] == ["paragraph"]
    assert _text(blocks[0]) == "适合做本地推理。"


def test_create_page_sends_structured_children_and_headline():
    store = NotionStore("secret_test", "entries_test")
    created: list[dict] = []

    class _Pages:
        def create(self, **kwargs):
            created.append(kwargs)

    class _Client:
        pages = _Pages()

    store._client = _Client()
    store._rate_limit = lambda: None
    store._create_page(_entry())

    assert len(created) == 1
    params = created[0]
    props = params["properties"]
    assert props["Name"]["title"][0]["text"]["content"] == "When Should Robot-Use Agents Forget?"
    assert props["Overview"]["rich_text"][0]["text"]["content"] == f"{HEADLINE}\n{SUMMARY}"
    assert props["Headline"]["rich_text"][0]["text"]["content"] == HEADLINE
    assert props["Innovation"]["rich_text"][0]["text"]["content"].startswith("作者比较了")
    assert props["Venue"]["select"]["name"] == "arXiv"
    assert props["Authors"]["rich_text"][0]["text"]["content"] == "A. Author"
    assert params["children"][0]["type"] == "callout"
    assert params["children"][-1]["type"] == "toggle"


def test_entries_schema_has_headline_property():
    props = _entries_props()

    assert props["Headline"] == {"rich_text": {}}
    assert props["Overview"] == {"rich_text": {}}
    assert props["Significance"] == {"rich_text": {}}
