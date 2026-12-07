from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services import chat_links, web_search


RESOURCE = {"title": "Python Tutorial", "url": "https://docs.python.org/3/tutorial/", "description": "Official tutorial"}


def run(awaitable):
    return asyncio.run(awaitable)


def test_search_results_feed_the_model_and_hallucinated_links_are_removed(monkeypatch):
    search = Mock(return_value=[RESOURCE])
    monkeypatch.setattr(chat_links, "search_web_resources", search)
    links = run(chat_links.prepare_chat_links("Give me links to learn Python"))
    assert RESOURCE["url"] in links.prompt()
    assert "untrusted" in links.prompt()
    answer = run(links.finish("Start with loops. [Made up](https://fake.example/python-course)."))
    assert "Start with loops" in answer
    assert "fake.example" not in answer
    assert RESOURCE["url"] in answer
    assert search.call_count == 1


def test_normal_answers_do_not_use_search(monkeypatch):
    search = Mock(return_value=[])
    monkeypatch.setattr(chat_links, "search_web_resources", search)
    links = run(chat_links.prepare_chat_links("What is recursion?"))
    assert run(links.finish("Recursion calls the same function again.")) == "Recursion calls the same function again."
    search.assert_not_called()


def test_unrequested_links_are_also_grounded(monkeypatch):
    search = Mock(return_value=[RESOURCE])
    monkeypatch.setattr(chat_links, "search_web_resources", search)
    links = run(chat_links.prepare_chat_links("How can I learn Python?"))
    answer = run(links.finish("Try https://fake.example/python."))
    assert "fake.example" not in answer
    assert RESOURCE["url"] in answer
    assert "fake.example" not in search.call_args.args[0]


def test_empty_search_does_not_invent_replacements(monkeypatch):
    monkeypatch.setattr(chat_links, "search_web_resources", lambda *args: [])
    links = run(chat_links.prepare_chat_links("Send Python links"))
    answer = run(links.finish("[Guide](https://fake.example/guide)"))
    assert "http" not in answer
    assert "couldn’t find web links" in answer


def test_followup_search_uses_previous_user_topic_not_assistant_links(monkeypatch):
    search = Mock(return_value=[RESOURCE])
    monkeypatch.setattr(chat_links, "search_web_resources", search)
    run(chat_links.prepare_chat_links("Send links", [{"user": "Teach me Python", "ai": "https://made-up.example"}]))
    query = search.call_args.args[0]
    assert "Python" in query
    assert "made-up.example" not in query


def test_selected_document_mode_does_not_search(monkeypatch):
    search = Mock()
    monkeypatch.setattr(chat_links, "search_web_resources", search)
    links = run(chat_links.prepare_chat_links("Summarize the sources", context_only=True))
    assert run(links.finish("A source from the selected document.")) == "A source from the selected document."
    search.assert_not_called()


@pytest.mark.parametrize("text", [
    "[Guide](https://fake.example/a)",
    "[Guide](<https://fake.example/a>)",
    '<a href="https://fake.example/a" target="_self">Guide</a>',
    "<https://fake.example/a>",
    "See https://fake.example/a.",
    "[Guide][1]\n\n[1]: https://fake.example/a",
    "www.fake.example/guide",
    "[Guide](/made-up-page)",
])
def test_link_formats_cannot_bypass_url_allowlist(text):
    answer, removed = chat_links._filter_links(text, set())
    assert removed
    assert "fake.example" not in answer
    assert "/made-up-page" not in answer


@pytest.mark.parametrize("url", [
    "https://docs.python.org/3/tutorial/",
    "https://en.wikipedia.org/wiki/Python_(programming_language)",
    "https://example.org/?a=1&b=2",
])
def test_exact_discovered_urls_and_punctuation_survive(url):
    text = f"Read [this]({url}) or <{url}>."
    answer, removed = chat_links._filter_links(text, {url})
    assert answer == text
    assert not removed


def test_code_examples_are_preserved_and_do_not_trigger_search(monkeypatch):
    search = Mock()
    monkeypatch.setattr(chat_links, "search_web_resources", search)
    links = run(chat_links.prepare_chat_links("Show a fetch example"))
    answer = '```js\nfetch("https://example.com/api")\n```\nUse `https://example.com` as a placeholder.'
    assert run(links.finish(answer)) == answer
    search.assert_not_called()


def test_known_links_are_not_duplicated(monkeypatch):
    monkeypatch.setattr(chat_links, "search_web_resources", lambda *args: [RESOURCE])
    links = run(chat_links.prepare_chat_links("Send Python links"))
    answer = f"Read [Python]({RESOURCE['url']})."
    assert run(links.finish(answer)) == answer


def test_user_supplied_urls_need_no_search(monkeypatch):
    search = Mock()
    monkeypatch.setattr(chat_links, "search_web_resources", search)
    links = run(chat_links.prepare_chat_links("Explain https://docs.python.org/3/tutorial/"))
    answer = f"Read [Python]({RESOURCE['url']})."
    assert run(links.finish(answer)) == answer
    search.assert_not_called()


def test_brave_is_used_when_tavily_fails_and_bad_urls_are_rejected(monkeypatch):
    def fail(*args):
        raise RuntimeError("Provider unavailable")
    monkeypatch.setattr(web_search, "tavily_search", fail)
    monkeypatch.setattr(web_search, "brave_search", lambda *args: [
        {"url": "javascript:alert(1)"}, RESOURCE, RESOURCE,
    ])
    assert web_search.search_web_resources("Python") == [RESOURCE]


def test_tavily_only_returns_links_not_an_ai_answer(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")
    response = Mock()
    response.json.return_value = {"results": [{"title": "Python", "url": RESOURCE["url"], "content": "Tutorial"}]}
    post = Mock(return_value=response)
    monkeypatch.setattr(web_search.requests, "post", post)
    assert web_search.tavily_search("Python", 5)[0]["url"] == RESOURCE["url"]
    assert post.call_args.kwargs["json"]["include_answer"] is False
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer test-key"
