"""arXiv full-text excerpts — only key sections, math readable, references dropped."""

from __future__ import annotations

import httpx

from mimir.sources.arxiv import arxiv_id, fetch_paper_text, fulltext_from_html

SAMPLE_HTML = """
<html><body>
<article class="ltx_document">
  <section class="ltx_section">
    <h2>1 Introduction</h2>
    <p>Long-horizon agents fail because they cannot track subgoals across turns.</p>
  </section>
  <section class="ltx_section">
    <h2>2 Related Work</h2>
    <p>Prior planners rely on hand-written heuristics and static demonstrations.</p>
  </section>
  <section class="ltx_section">
    <h2>3 Method</h2>
    <p>We score each subgoal with <math alttext="s(x)"><mi>s</mi></math> and prune low-score branches.</p>
    <figure><figcaption>Figure 1: a pipeline diagram that should be dropped.</figcaption></figure>
  </section>
  <section class="ltx_section">
    <h2>4 Experiments</h2>
    <p>On SWE-bench the method raises resolve rate from 31% to 48% over the baseline.</p>
  </section>
  <section class="ltx_bibliography">
    <h2>References</h2>
    <p>[1] A cited paper that must not appear in the excerpt.</p>
  </section>
</article>
</body></html>
"""


def test_arxiv_id_accepts_abs_pdf_and_versioned_links():
    assert arxiv_id("https://arxiv.org/abs/2606.12345") == "2606.12345"
    assert arxiv_id("http://arxiv.org/pdf/2606.12345v2.pdf") == "2606.12345v2"
    assert arxiv_id("https://arxiv.org/abs/cs/0601001") == "cs/0601001"
    assert arxiv_id("https://example.com/paper") is None


def test_fulltext_keeps_key_sections_and_drops_junk():
    text = fulltext_from_html(SAMPLE_HTML)

    assert "Introduction" in text
    assert "Method" in text
    assert "Experiments" in text
    assert "31% to 48%" in text
    assert "s(x)" in text
    assert "Related Work" not in text
    assert "a pipeline diagram" not in text
    assert "References" not in text


def test_fulltext_respects_budget_and_sentence_boundary():
    long_body = " ".join(["This sentence explains one detail of the method."] * 400)
    html = f"<html><body><article><section class='ltx_section'><h2>Method</h2><p>{long_body}</p></section></article></body></html>"

    text = fulltext_from_html(html, budget=500)

    assert len(text) <= 500
    assert text.rstrip(".").endswith("method")


async def test_fetch_paper_text_returns_empty_when_html_missing():
    transport = httpx.MockTransport(lambda request: httpx.Response(404))
    async with httpx.AsyncClient(transport=transport) as client:
        assert await fetch_paper_text("https://arxiv.org/abs/2606.00001", client=client) == ""


async def test_fetch_paper_text_extracts_from_html():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=SAMPLE_HTML))
    async with httpx.AsyncClient(transport=transport) as client:
        text = await fetch_paper_text("https://arxiv.org/abs/2606.00001", client=client)

    assert "Method" in text


ATOM_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2606.12345v2</id>
    <link href="http://arxiv.org/abs/2606.12345v2" rel="alternate" type="text/html"/>
    <title>New paper</title>
    <summary>Some <b>important</b> result.</summary>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/cs/0601001v1</id>
    <link href="http://arxiv.org/abs/cs/0601001v1" rel="alternate" type="text/html"/>
    <title>Old paper</title>
    <summary>Legacy id abstract.</summary>
  </entry>
</feed>
"""


async def test_fetch_abstracts_maps_normalized_ids_and_strips_html():
    from mimir.sources.arxiv import fetch_abstracts

    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=ATOM_SAMPLE))
    async with httpx.AsyncClient(transport=transport) as client:
        abstracts = await fetch_abstracts(["2606.12345v2", "cs/0601001"], client=client)

    assert abstracts == {
        "2606.12345": "Some important result.",
        "cs/0601001": "Legacy id abstract.",
    }


async def test_fetch_abstracts_batches_ids_and_omits_missing():
    from mimir.sources.arxiv import fetch_abstracts

    requests: list[httpx.Request] = []
    responses = [
        ATOM_SAMPLE,
        """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"></feed>""",
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text=responses[len(requests) - 1])

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        abstracts = await fetch_abstracts(
            ["2606.12345", "cs/0601001", "2606.99999"], client=client, batch=2, delay=0,
        )

    assert len(requests) == 2
    assert requests[0].url.params["id_list"] == "2606.12345,cs/0601001"
    assert requests[1].url.params["id_list"] == "2606.99999"
    assert "2606.99999" not in abstracts
    assert set(abstracts) == {"2606.12345", "cs/0601001"}


async def test_get_retries_after_arxiv_429(monkeypatch):
    import mimir.sources.arxiv as arxiv_mod

    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(arxiv_mod.asyncio, "sleep", fake_sleep)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, text="ok")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        body = await arxiv_mod._get(client, arxiv_mod.ARXIV_API, params={"id_list": "2606.12345"})

    assert body == "ok"
    assert calls == 2
    assert waits == [7.0]
