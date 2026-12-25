"""Paper enrichment — full-text excerpts reach the model, new fields stay capped."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import mimir.enrich as enrich_mod
from mimir.enrich import Enricher, _entry_body, _validate
from mimir.models import EntryType, RawEntry


def test_entry_body_appends_paper_excerpts():
    entry = RawEntry(
        title="A Paper",
        link="https://arxiv.org/abs/2606.00001",
        summary="Abstract text.",
        published=datetime.now(UTC),
        source="arxiv:AI,CL",
        entry_type=EntryType.PAPER,
    )

    assert "Paper excerpts" not in _entry_body(entry)
    body = _entry_body(entry, "## Method\nWe do X.")
    assert "Summary: Abstract text." in body
    assert "## Method\nWe do X." in body


async def test_paper_process_sends_fulltext_and_maps_new_schema(
    monkeypatch, llm_cfg, sample_raw_entries,
):
    captured: dict[str, object] = {}

    async def fake_fetch(link, *, client, budget=None):
        captured["link"] = link
        return "## Experiments\nAccuracy rises from 20 to 35."

    def fake_completion(**params):
        captured["body"] = params["messages"][1]["content"]
        captured["system"] = params["messages"][0]["content"]
        captured["temperature"] = params["temperature"]
        payload = json.dumps({
            "topic": "ai_agent",
            "priority": "high",
            "headline": "旧对话会带偏机器人",
            "summary": "滑落后旧对话还在说已经抓住。",
            "points": ["对照实验只改一个条件。", "清空太晚耗尽步数。"],
            "significance": "做长程操作的团队适用。",
        })
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=payload))]
        )

    monkeypatch.setattr(enrich_mod, "fetch_paper_text", fake_fetch)
    monkeypatch.setattr(enrich_mod, "completion", fake_completion)

    entry = sample_raw_entries[0]
    entry.link = "https://arxiv.org/abs/2606.00001"
    result = await Enricher(llm_cfg).process(entry)

    assert captured["link"] == entry.link
    assert "Paper excerpts" in captured["body"]
    assert "Accuracy rises from 20 to 35." in captured["body"]
    assert captured["temperature"] == 0.4

    assert result.headline == "旧对话会带偏机器人"
    assert result.overview == "滑落后旧对话还在说已经抓住。"
    assert result.points == ["对照实验只改一个条件。", "清空太晚耗尽步数。"]
    # Legacy Notion table/column compatibility.
    assert result.innovation == "对照实验只改一个条件。\n清空太晚耗尽步数。"
    assert result.significance == "做长程操作的团队适用。"
    assert result.topic == "ai_agent"
    assert result.priority == "high"


def test_validate_paper_caps_fields_and_cleans_points():
    result = _validate(
        {
            "topic": "rag",
            "priority": "high",
            "headline": "h" * 60,
            "summary": "s" * 250,
            "points": ["- first", "   ", "2. second", "x" * 150, "third", "fourth", "fifth"],
            "significance": "g" * 150,
        },
        EntryType.PAPER,
    )

    assert len(result["headline"]) == 40
    assert len(result["overview"]) == 170
    assert result["points"] == ["first", "second", "x" * 100, "third"]
    assert len(result["significance"]) == 90


def test_validate_paper_accepts_points_as_multiline_string():
    result = _validate(
        {
            "topic": "rag",
            "priority": "low",
            "headline": "h",
            "summary": "s",
            "points": "• alpha\n• beta\n\n",
            "significance": "g",
        },
        EntryType.PAPER,
    )

    assert result["points"] == ["alpha", "beta"]


def test_validate_paper_falls_back_to_legacy_overview_key():
    result = _validate(
        {"topic": "rag", "priority": "low", "overview": "old style"}, EntryType.PAPER,
    )

    assert result["overview"] == "old style"
    assert result["points"] == []
