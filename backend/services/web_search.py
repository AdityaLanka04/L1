"""Web resource discovery shared by learning paths and chat (no AI answers)."""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)


def brave_search(query: str, max_results: int) -> List[Dict[str, Any]]:
    key = os.getenv("BRAVE_SEARCH_API_KEY")
    if not key:
        return []
    response = requests.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={"q": query, "count": max(1, min(max_results, 10)), "safesearch": "moderate"},
        headers={"Accept": "application/json", "X-Subscription-Token": key},
        timeout=10,
    )
    response.raise_for_status()
    results = response.json().get("web", {}).get("results", [])
    return [
        {
            "title": item.get("title"),
            "url": item.get("url"),
            "description": item.get("description"),
            "source": urlparse(item.get("url") or "").netloc.replace("www.", ""),
        }
        for item in results
        if item.get("url")
    ]

def tavily_search(query: str, max_results: int) -> List[Dict[str, Any]]:
    key = os.getenv("TAVILY_API_KEY")
    if not key:
        return []
    response = requests.post(
        "https://api.tavily.com/search",
        json={
            "query": query,
            "search_depth": "basic",
            "max_results": max(1, min(max_results, 10)),
            "include_answer": False,
        },
        headers={"Authorization": f"Bearer {key}"},
        timeout=12,
    )
    response.raise_for_status()
    results = response.json().get("results", [])
    return [
        {
            "title": item.get("title"),
            "url": item.get("url"),
            "description": item.get("content"),
            "source": urlparse(item.get("url") or "").netloc.replace("www.", ""),
        }
        for item in results
        if item.get("url")
    ]

def search_web_resources(query: str, max_results: int = 5) -> list[dict]:
    """Use the same Tavily-first, Brave-fallback order as learning paths."""
    resources = []
    seen = set()
    limit = max(1, min(max_results, 10))
    for search in (tavily_search, brave_search):
        try:
            for item in search(query, limit - len(resources)):
                url = str(item.get("url") or "").strip()
                parsed = urlparse(url)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
                    continue
                if url in seen:
                    continue
                seen.add(url)
                resources.append({
                    "url": url,
                    "title": str(item.get("title") or parsed.hostname)[:180],
                    "description": str(item.get("description") or "")[:500],
                })
                if len(resources) >= limit:
                    return resources
        except Exception:
            # Provider exceptions may contain authentication headers or query text.
            logger.warning("Chat link search provider failed: %s", search.__name__)
    return resources
