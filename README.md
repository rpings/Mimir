# Mimir

> Drink from the well of knowledge in the AI era.

Mimir is an AI-powered knowledge base that automatically collects, processes, and archives information from ArXiv, GitHub, Hacker News, and Chinese AI news (量子位). Entries are organized into a Notion kanban board with AI-generated summaries, topic classification, and priority ratings.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

## Quick Start

```bash
git clone https://github.com/rpings/Mimir.git
cd Mimir
pip install -e .
cp .env.example .env   # edit with your keys
mimir setup            # create Notion databases
mimir collect          # collect and process entries
```

## Required Environment Variables

| Variable | Description |
|----------|-------------|
| `LLM_API_KEY` | API key for LLM provider (e.g., DeepSeek) |
| `NOTION_TOKEN` | Notion integration token |
| `NOTION_ENTRIES_DB_ID` | Database ID for collected entries |
| `NOTION_PARENT_PAGE_ID` | Parent page for `mimir setup` to create databases under |

## CLI Commands

| Command | Description |
|---------|-------------|
| `mimir setup` | Create Entries and Reports databases in Notion |
| `mimir collect [--dry-run]` | Fetch sources, enrich with AI, write to Entries DB |
| `mimir report [--date YYYY-MM-DD]` | Generate the monthly report, publish to GitHub Pages, write to Reports DB |

### collect

Downloads new content from all sources, deduplicates against existing Notion entries, runs AI enrichment (topic classification, summarization, priority scoring), and writes new entries to the Entries database.

Use `--dry-run` to preview what would be collected without writing anything.

### 论文摘要格式

每篇论文生成四个字段，写入 Notion 时同时落到卡片属性与页面正文：

| 字段 | 内容 | 用途 |
|------|------|------|
| `headline` | ≤22 字完整短句，说清这篇论文做了什么或发现了什么 | 卡片首行、页面提示框标题 |
| `summary` | 1–2 句自然中文，30–55 字（硬上限 60 字），不以「作者」开头 | 卡片预览（`Overview` 属性）、页面提示框正文 |
| `points` | 2–4 条 20–55 字要点 | 页面「关键细节」列表，也合并写入 `Innovation` 兼容旧视图 |
| `significance` | ≤45 字：谁用得上 / 作者承认的局限 | 页面「谁用得上 / 局限」，也写入 `Significance` |

页面正文还包含一行元信息（作者 · 发表日期 · 原文链接）与折叠的「英文摘要」。旧数据库首次写入前会自动补齐 `Headline` 属性。

### 刷新已有论文摘要

旧摘要可以按当前 prompt 与正文节选重新生成：

```bash
python scripts/refresh_paper_summaries.py                          # 预览最近 30 天 10 篇，不写入
python scripts/refresh_paper_summaries.py --limit 30               # 预览 30 篇
python scripts/refresh_paper_summaries.py --since 2026-11-25 --limit 0 --topic "AI Agent"
python scripts/refresh_paper_summaries.py --since 1970-01-01 --limit 0 --apply   # 全部旧论文，确认后写入
```

默认跳过已有 `Headline` 的页面（视为已刷新），加 `--force` 可重新生成；`--apply` 会在终端确认，非交互环境需额外加 `--yes`。只更新摘要相关属性，不动状态、主题和日期。

### setup

Creates the required Notion databases (Entries DB and Reports DB) with the correct schema under the specified parent page. Run once after initial configuration.

### report

Generates a monthly HTML report summarizing trends, featured papers, notable projects, and important news. Reports are published to GitHub Pages and linked from the Reports database.

By default it covers the most recently *completed* calendar month, so a run on the 1st never reports a month that is still filling up. Use `--date YYYY-MM-DD` to backfill: it reports the whole month containing that date.

## Configuration

See `mimir.toml` for all configuration options. Each option includes inline documentation and the corresponding environment variable override.

## Architecture

| Layer | Technology |
|-------|-----------|
| Sources | ArXiv API, GitHub Trending, Hacker News, 量子位 |
| AI Processing | DeepSeek (3 prompts: paper, project, news) |
| Storage | Notion (Entries DB + Reports DB) |
| Scheduling | GitHub Actions (daily collect, monthly report) |
| Reports | Jinja2 + HTML → GitHub Pages |

See the [design docs](https://github.com/rpings/wiki) for detailed architecture and technical decisions.

## License

MIT License - see [LICENSE](LICENSE) file.
