"""Data types for Mimir v2."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class EntryType(StrEnum):
    PAPER = "paper"
    REPO = "repo"
    NEWS = "news"


@dataclass
class RawEntry:
    """Output of source collectors."""
    title: str
    link: str
    summary: str
    published: datetime
    source: str
    entry_type: EntryType
    extra: dict = field(default_factory=dict)


@dataclass
class EnrichedEntry(RawEntry):
    """Output of AI processing, ready for Notion."""
    # Common
    topic: str = ""
    priority: str = "medium"
    # Paper
    headline: str = ""
    overview: str = ""
    innovation: str = ""
    significance: str = ""
    points: list[str] = field(default_factory=list)
    authors: str = ""
    venue: str = ""
    # Repo
    use_case: str = ""
    stars: int = 0
    # News
    key_point: str = ""
    verification: str = ""

    def page_body(self) -> str:
        """Plain-text fallback body; papers render as structured blocks instead."""
        if self.entry_type == EntryType.PAPER:
            parts = [p for p in (self.headline, self.overview) if p]
            parts.extend(self.points)
            if self.significance:
                parts.append(self.significance)
            return "\n\n".join(parts)
        if self.entry_type == EntryType.REPO:
            return self.use_case or ""
        return self.key_point or ""


@dataclass
class TopicDef:
    """One topic in the AI taxonomy."""
    id: str
    name: str
    description: str
