"""Web search (SearXNG, Brave, Tavily, Serper) and SSRF-safe web_fetch tools (AC-9.1–9.3)."""

import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.ssrf import ResolverFunc, SSRFBlockedError, pinned_fetch
from app.services.llm.types import scrub_secret
from app.services.settings import get_web_search_config

_web_transport_override: httpx.AsyncBaseTransport | None = None
_ssrf_resolver_override: ResolverFunc | None = None

_SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "iframe", "template", "canvas"})
_BOILERPLATE_TAGS = frozenset({"nav", "footer", "aside"})
_BLOCK_TAGS = frozenset(
    {"p", "div", "section", "article", "main", "blockquote", "tr", "hr", "br", "pre"}
)
_HEADING_LEVELS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


def set_web_transport_override(transport: httpx.AsyncBaseTransport | None) -> None:
    """Test hook for mocking outbound search/fetch HTTP transports."""
    global _web_transport_override
    _web_transport_override = transport


def set_ssrf_resolver_override(resolver: ResolverFunc | None) -> None:
    """Test hook for deterministic DNS resolution in SSRF tests."""
    global _ssrf_resolver_override
    _ssrf_resolver_override = resolver


class _MarkdownHTMLParser(HTMLParser):
    def __init__(self, base_url: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title_parts: list[str] = []
        self.out: list[str] = []
        self._skip_depth = 0
        self._in_title = False
        self._in_pre = False
        self._in_code = False
        self._link_href: str | None = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = True
            return
        if t in _SKIP_TAGS or t in _BOILERPLATE_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t in _HEADING_LEVELS:
            level = _HEADING_LEVELS[t]
            self.out.append(f"\n\n{'#' * level} ")
        elif t == "br":
            self.out.append("\n")
        elif t == "hr":
            self.out.append("\n\n---\n\n")
        elif t == "li":
            self.out.append("\n- ")
        elif t == "pre":
            self._in_pre = True
            self.out.append("\n\n```\n")
        elif t == "code" and not self._in_pre:
            self._in_code = True
            self.out.append("`")
        elif t == "a":
            attr_map = dict(attrs)
            href = (attr_map.get("href") or "").strip()
            if href and not href.startswith(("javascript:", "mailto:", "data:", "#")):
                self._link_href = urljoin(self.base_url, href) if self.base_url else href
                self._link_text = []
        elif t in _BLOCK_TAGS:
            self.out.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
            return
        if t in _SKIP_TAGS or t in _BOILERPLATE_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t in _HEADING_LEVELS or t in ("p", "blockquote"):
            self.out.append("\n\n")
        elif t == "pre":
            self._in_pre = False
            self.out.append("\n```\n\n")
        elif t == "code" and self._in_code:
            self._in_code = False
            self.out.append("`")
        elif t == "a" and self._link_href is not None:
            label = " ".join("".join(self._link_text).split()).strip()
            if label:
                self.out.append(f"[{label}]({self._link_href})")
            self._link_href = None
            self._link_text = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
            return
        if self._skip_depth > 0:
            return
        if self._link_href is not None:
            self._link_text.append(data)
            return
        if self._in_pre:
            self.out.append(data)
        else:
            collapsed = re.sub(r"\s+", " ", data)
            self.out.append(collapsed)

    def result(self) -> tuple[str, str]:
        title = " ".join("".join(self.title_parts).split()).strip()
        raw = "".join(self.out)
        # Clean whitespace per line and collapse excessive blank lines.
        lines = [line.strip() if not line.startswith("```") else line for line in raw.splitlines()]
        text = "\n".join(lines)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return title, text


def html_to_markdown(html: str, *, base_url: str = "") -> tuple[str, str]:
    """Convert HTML into (title, clean_markdown_text)."""
    parser = _MarkdownHTMLParser(base_url=base_url)
    parser.feed(html)
    parser.close()
    return parser.result()


async def run_web_search(
    db: AsyncSession,
    settings: Settings,
    *,
    query: str,
    max_results: int = 5,
) -> dict[str, Any]:
    """Execute a web search using the configured backend (searxng/brave/tavily/serper)."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return {"error": "Search query must not be empty.", "results": []}

    limit = max(1, min(int(max_results), 20))
    backend, base_url, api_key = await get_web_search_config(db, settings)
    if backend == "none":
        return {
            "query": cleaned_query,
            "backend": "none",
            "disabled": True,
            "error": "Web search is disabled by the administrator.",
            "results": [],
        }
    timeout = httpx.Timeout(settings.web_fetch_timeout_seconds, connect=10.0)

    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=False,
            transport=_web_transport_override,
        ) as client:
            if backend == "searxng":
                endpoint = f"{(base_url or settings.searxng_url).rstrip('/')}/search"
                resp = await client.get(
                    endpoint,
                    params={"q": cleaned_query, "format": "json"},
                    headers={"Accept": "application/json"},
                )
                resp.raise_for_status()
                data = resp.json()
                raw_results = data.get("results") if isinstance(data, dict) else []
                results = [
                    {
                        "title": str(r.get("title") or "").strip(),
                        "url": str(r.get("url") or "").strip(),
                        "snippet": str(r.get("content") or r.get("snippet") or "").strip(),
                    }
                    for r in (raw_results or [])[:limit]
                    if isinstance(r, dict) and r.get("url")
                ]

            elif backend == "brave":
                if not api_key:
                    return {
                        "backend": backend,
                        "error": "Brave Search API key is not configured.",
                        "results": [],
                    }
                endpoint = (
                    f"{base_url.rstrip('/')}"
                    if base_url
                    else "https://api.search.brave.com/res/v1/web/search"
                )
                resp = await client.get(
                    endpoint,
                    params={"q": cleaned_query, "count": limit},
                    headers={
                        "Accept": "application/json",
                        "X-Subscription-Token": api_key,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                web_block = data.get("web") if isinstance(data, dict) else {}
                raw_results = web_block.get("results") if isinstance(web_block, dict) else []
                results = [
                    {
                        "title": str(r.get("title") or "").strip(),
                        "url": str(r.get("url") or "").strip(),
                        "snippet": str(r.get("description") or "").strip(),
                    }
                    for r in (raw_results or [])[:limit]
                    if isinstance(r, dict) and r.get("url")
                ]

            elif backend == "tavily":
                if not api_key:
                    return {
                        "backend": backend,
                        "error": "Tavily API key is not configured.",
                        "results": [],
                    }
                endpoint = (
                    f"{base_url.rstrip('/')}" if base_url else "https://api.tavily.com/search"
                )
                resp = await client.post(
                    endpoint,
                    json={
                        "api_key": api_key,
                        "query": cleaned_query,
                        "max_results": limit,
                    },
                    headers={"Accept": "application/json"},
                )
                resp.raise_for_status()
                data = resp.json()
                raw_results = data.get("results") if isinstance(data, dict) else []
                results = [
                    {
                        "title": str(r.get("title") or "").strip(),
                        "url": str(r.get("url") or "").strip(),
                        "snippet": str(r.get("content") or "").strip(),
                    }
                    for r in (raw_results or [])[:limit]
                    if isinstance(r, dict) and r.get("url")
                ]

            elif backend == "serper":
                if not api_key:
                    return {
                        "backend": backend,
                        "error": "Serper API key is not configured.",
                        "results": [],
                    }
                endpoint = (
                    f"{base_url.rstrip('/')}" if base_url else "https://google.serper.dev/search"
                )
                resp = await client.post(
                    endpoint,
                    json={"q": cleaned_query, "num": limit},
                    headers={
                        "Accept": "application/json",
                        "X-API-KEY": api_key,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                raw_results = data.get("organic") if isinstance(data, dict) else []
                results = [
                    {
                        "title": str(r.get("title") or "").strip(),
                        "url": str(r.get("link") or r.get("url") or "").strip(),
                        "snippet": str(r.get("snippet") or "").strip(),
                    }
                    for r in (raw_results or [])[:limit]
                    if isinstance(r, dict) and (r.get("link") or r.get("url"))
                ]
            else:
                return {
                    "backend": backend,
                    "error": f"Unsupported search backend: {backend}",
                    "results": [],
                }

        return {"query": cleaned_query, "backend": backend, "results": results}
    except httpx.HTTPStatusError as exc:
        return {
            "query": cleaned_query,
            "backend": backend,
            "error": scrub_secret(
                f"Search backend returned HTTP {exc.response.status_code}.", api_key
            ),
            "results": [],
        }
    except httpx.TimeoutException:
        return {
            "query": cleaned_query,
            "backend": backend,
            "error": "Search request timed out.",
            "results": [],
        }
    except (httpx.RequestError, ValueError) as exc:
        return {
            "query": cleaned_query,
            "backend": backend,
            "error": scrub_secret(f"Search request failed: {type(exc).__name__}.", api_key),
            "results": [],
        }


async def run_web_fetch(
    settings: Settings,
    *,
    url: str,
) -> dict[str, Any]:
    """Fetch a public URL with strict pinned-IP SSRF protection and extract clean Markdown."""
    cleaned = url.strip()
    if not cleaned:
        return {"error": "URL must not be empty."}

    try:
        resp = await pinned_fetch(
            cleaned,
            timeout=settings.web_fetch_timeout_seconds,
            max_bytes=settings.web_fetch_max_bytes,
            max_redirects=5,
            resolver=_ssrf_resolver_override,
            transport_override=_web_transport_override,
        )
    except SSRFBlockedError as exc:
        return {"error": str(exc), "url": cleaned, "blocked": True}
    except httpx.TimeoutException:
        return {"error": "Fetch request timed out.", "url": cleaned}
    except httpx.RequestError as exc:
        return {"error": f"Fetch failed: {type(exc).__name__}.", "url": cleaned}

    if resp.status_code >= 400:
        return {
            "url": resp.final_url,
            "status_code": resp.status_code,
            "error": f"Remote server returned HTTP {resp.status_code}.",
        }

    decoded = resp.body.decode("utf-8", errors="replace")
    ctype = resp.content_type.lower()
    if "html" in ctype or decoded.lstrip().lower().startswith(("<!doctype html", "<html")):
        title, content = html_to_markdown(decoded, base_url=resp.final_url)
    else:
        title = ""
        content = decoded.strip()

    truncated = resp.truncated
    if len(content) > settings.web_fetch_max_output_chars:
        content = content[: settings.web_fetch_max_output_chars] + "\n... [truncated]"
        truncated = True

    return {
        "url": resp.final_url,
        "title": title or resp.final_url,
        "content_type": resp.content_type.split(";", 1)[0].strip(),
        "content": content,
        "truncated": truncated,
    }
