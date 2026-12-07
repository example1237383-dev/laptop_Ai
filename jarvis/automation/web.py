"""Web search tool.

Uses the DuckDuckGo Instant Answer API (no API key required) for a real network
lookup, and falls back to opening a browser search when the API has no instant
answer. Network failures are reported honestly - JARVIS never invents results.
"""
from __future__ import annotations

import webbrowser
from typing import Any, Dict, List
from urllib.parse import quote_plus

import httpx

from ..security.permissions import ToolPermissionError, ToolSpec

DDG_URL = "https://api.duckduckgo.com/"


async def tool_web_search(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    query = str(args.get("query") or args.get("q") or "").strip()
    if not query:
        raise ToolPermissionError("What should I search for?")
    results: List[Dict[str, str]] = []
    abstract = ""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                DDG_URL,
                params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
                headers={"User-Agent": "JARVIS/1.0"},
            )
        if resp.status_code == 200:
            payload = resp.json()
            abstract = (payload.get("AbstractText") or "").strip()
            if payload.get("AbstractURL"):
                results.append(
                    {
                        "title": payload.get("Heading") or query,
                        "url": payload["AbstractURL"],
                        "snippet": abstract[:400],
                    }
                )
            for topic in payload.get("RelatedTopics") or []:
                if len(results) >= 6:
                    break
                if isinstance(topic, dict) and topic.get("FirstURL"):
                    results.append(
                        {
                            "title": (topic.get("Text") or "")[:120],
                            "url": topic["FirstURL"],
                            "snippet": (topic.get("Text") or "")[:400],
                        }
                    )
    except Exception as exc:
        open_browser = bool(args.get("open_browser", True))
        if open_browser:
            webbrowser.open(f"https://duckduckgo.com/?q={quote_plus(query)}")
        return {
            "status": "error",
            "summary": (
                f"I could not reach the search service ({type(exc).__name__}). "
                + ("I opened a browser search instead." if open_browser else "")
            ),
            "data": {"query": query, "results": [], "network": False},
        }

    if abstract:
        return {
            "summary": f"Here is what I found about '{query}': {abstract[:600]}",
            "data": {"query": query, "results": results, "abstract": abstract, "network": True},
        }
    if results:
        top = results[0]
        return {
            "summary": f"Top result for '{query}': {top['title']} - {top['snippet'][:300]}",
            "data": {"query": query, "results": results, "network": True},
        }
    if bool(args.get("open_browser", True)):
        webbrowser.open(f"https://duckduckgo.com/?q={quote_plus(query)}")
        return {
            "summary": f"I have no instant answer for '{query}', so I opened a full search in your browser.",
            "data": {"query": query, "results": [], "network": True, "browser": True},
        }
    return {
        "summary": f"I found no instant answer for '{query}'.",
        "data": {"query": query, "results": [], "network": True},
    }


def specs() -> List[ToolSpec]:
    return [
        ToolSpec(
            name="web_search",
            description="Search the web (DuckDuckGo instant answers) and optionally open the results in a browser.",
            handler=tool_web_search,
            params={"query": "string", "open_browser": "bool?"},
            category="web",
            read_only=True,
        )
    ]
