"""
agentsre/tools/nimble_tool.py

Nimble Web API wrapper providing 3 tool functions for the agent:

  scrape_github_issues  -- Search a GitHub repo's issues via the GitHub
      Search API (JSON), routing the request through Nimble. Falls back
      to HTML scraping if rate-limited.

  scrape_changelog      -- Fetch GitHub releases via the GitHub API (JSON)
      or parse a raw CHANGELOG.md URL, both routed through Nimble.

  search_stackoverflow  -- Query the Stack Exchange API directly (no Nimble;
      SE's public API returns clean JSON and handles compression natively).

All Nimble functions share _fetch_via_nimble for consistent error handling.
Response shapes are the same as the Datadog/ClickHouse tools:
    {"success": bool, "data": [...], "error": str | None, "source_url": str}
"""

from __future__ import annotations

import base64
import json
import logging
import re
import urllib.parse

import httpx

logger = logging.getLogger(__name__)

_NIMBLE_BASE = "https://api.webit.live/api/v1/realtime/web"


# ---------------------------------------------------------------------------
# Shared utilities
# ---------------------------------------------------------------------------


def _build_nimble_headers(api_key: str) -> dict:
    """Build Nimble API request headers using HTTP Basic auth."""
    credentials = base64.b64encode(f"{api_key}:".encode()).decode()
    return {
        "Authorization": f"Basic {credentials}",
        "Content-Type": "application/json",
    }


def _extract_content(response_data: dict) -> str:
    """
    Extract page content from a Nimble API response.

    Handles multiple response shapes Nimble may return depending on
    API version and content type.
    """
    if "result" in response_data:
        result = response_data["result"]
        if isinstance(result, str):
            return result
        if isinstance(result, dict):
            for key in ("body", "html_content", "text_content", "content"):
                if key in result:
                    return result[key]
    for key in ("html_content", "body", "content"):
        if key in response_data:
            return response_data[key]
    return str(response_data)


def _strip_html(text: str) -> str:
    """Strip HTML tags from text."""
    return re.sub(r"<[^>]+>", "", text)


def _truncate(text: str, max_length: int) -> str:
    """Truncate text to max_length characters."""
    if not text or len(text) <= max_length:
        return text or ""
    return text[: max_length - 3] + "..."


def _parse_json_content(content: object) -> object:
    """Try to parse content as JSON. Returns the original if already parsed, None on failure."""
    if isinstance(content, (dict, list)):
        return content
    try:
        return json.loads(content)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None


async def _fetch_via_nimble(
    url: str,
    nimble_api_key: str,
    nimble_base_url: str,
    render: bool = False,
) -> dict:
    """
    Fetch a URL through the Nimble Web API.

    Args:
        url: Target URL to fetch.
        nimble_api_key: Nimble API key.
        nimble_base_url: Nimble base URL.
        render: Whether to render JavaScript (slow; default False).

    Returns:
        dict: {success, content (str), error}
    """
    headers = _build_nimble_headers(nimble_api_key)
    body = {"url": url, "render": render, "country": "US", "locale": "en"}

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(nimble_base_url, headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
            return {"success": True, "content": _extract_content(data), "error": None}
    except httpx.TimeoutException:
        return {
            "success": False,
            "content": "",
            "error": "Nimble API timed out after 30s",
        }
    except httpx.HTTPStatusError as e:
        return {
            "success": False,
            "content": "",
            "error": f"Nimble API returned {e.response.status_code}: {e.response.text[:200]}",
        }
    except Exception as e:
        return {
            "success": False,
            "content": "",
            "error": f"Unexpected error fetching via Nimble: {e}",
        }


# ---------------------------------------------------------------------------
# HTML/Markdown parsers (used as fallbacks)
# ---------------------------------------------------------------------------


def _parse_github_issues_html(repo: str, html: str, max_results: int) -> list[dict]:
    """Best-effort extraction of issue data from GitHub search results HTML."""
    issues = []
    seen: set[int] = set()
    pattern = rf'href="/{re.escape(repo)}/issues/(\d+)"[^>]*>([^<]+)<'
    for match in re.finditer(pattern, html):
        number = int(match.group(1))
        if number in seen:
            continue
        seen.add(number)
        title = match.group(2).strip()
        if not title or len(title) < 3:
            continue
        issues.append(
            {
                "number": number,
                "title": title,
                "state": "unknown",
                "labels": [],
                "created_at": "",
                "comments_count": 0,
                "url": f"https://github.com/{repo}/issues/{number}",
                "snippet": "",
            }
        )
        if len(issues) >= max_results:
            break
    return issues


def _parse_releases_html(html: str, max_entries: int, repo: str) -> list[dict]:
    """Best-effort extraction of release tags from GitHub releases HTML."""
    entries = []
    for match in re.finditer(r'href="[^"]+/releases/tag/([^"]+)"', html):
        version = match.group(1)
        entries.append(
            {
                "version": version,
                "date": "",
                "title": version,
                "body": "",
                "url": f"https://github.com/{repo}/releases/tag/{version}",
            }
        )
        if len(entries) >= max_entries:
            break
    return entries


def _parse_changelog_markdown(
    content: str, max_entries: int, source_url: str
) -> list[dict]:
    """
    Parse a CHANGELOG.md into versioned entries.

    Handles common formats:
        ## [1.2.3] - 2024-01-01
        ## 1.2.3 - 2024-01-01
        # v1.2.3
    """
    heading_re = re.compile(
        r"^#{1,3}\s+[\[\(]?v?([\d]+\.[\d]+\.?[\d]*(?:\.\d+)?)[^\n]*",
        re.MULTILINE,
    )
    matches = list(heading_re.finditer(content))
    entries = []

    for i, match in enumerate(matches[:max_entries]):
        version = match.group(1)
        heading_line = match.group(0).strip()
        date_match = re.search(r"(\d{4}-\d{2}-\d{2})", heading_line)
        date = date_match.group(1) if date_match else ""
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
        body_text = content[start:end].strip()
        entries.append(
            {
                "version": version,
                "date": date,
                "title": heading_line.lstrip("#").strip(),
                "body": _truncate(body_text, 500),
                "url": source_url,
            }
        )

    return entries


# ---------------------------------------------------------------------------
# Tool: scrape_github_issues
# ---------------------------------------------------------------------------


async def scrape_github_issues(
    repo: str,
    search_query: str,
    nimble_api_key: str,
    nimble_base_url: str = _NIMBLE_BASE,
    max_results: int = 5,
) -> dict:
    """
    Search GitHub issues for a repository using the GitHub Search API via Nimble.

    Uses the GitHub API (JSON) for reliable structured results. Falls back to
    HTML scraping if the API is rate-limited.

    Args:
        repo: GitHub repository in "owner/repo" format (e.g., "psycopg/psycopg2").
        search_query: Search terms (e.g., "connection pool leak").
        nimble_api_key: Nimble API key.
        nimble_base_url: Nimble Web API base URL.
        max_results: Maximum number of issues to return.

    Returns:
        dict with keys:
            success (bool)
            data (list[dict]): Issues with number, title, state, labels,
                created_at, comments_count, url, snippet (≤300 chars).
            error (str | None)
            source_url (str): The GitHub URL that was queried.
    """
    api_url = (
        f"https://api.github.com/search/issues"
        f"?q=repo:{urllib.parse.quote(repo)}+{urllib.parse.quote(search_query)}"
        f"&sort=updated&order=desc&per_page={max_results}"
    )

    nimble_result = await _fetch_via_nimble(api_url, nimble_api_key, nimble_base_url)
    if not nimble_result["success"]:
        return {
            "success": False,
            "data": [],
            "error": nimble_result["error"],
            "source_url": api_url,
        }

    data = _parse_json_content(nimble_result["content"])

    # Detect rate limiting or error response (GitHub returns {"message": "..."})
    rate_limited = isinstance(data, dict) and "message" in data and "items" not in data
    if data is None or rate_limited:
        html_url = f"https://github.com/{repo}/issues?q={urllib.parse.quote(search_query)}"
        html_result = await _fetch_via_nimble(html_url, nimble_api_key, nimble_base_url)
        if not html_result["success"]:
            return {
                "success": False,
                "data": [],
                "error": html_result["error"],
                "source_url": html_url,
            }
        issues = _parse_github_issues_html(repo, html_result["content"], max_results)
        return {"success": True, "data": issues, "error": None, "source_url": html_url}

    if not isinstance(data, dict) or "items" not in data:
        return {"success": True, "data": [], "error": None, "source_url": api_url}

    issues = []
    for item in data["items"][:max_results]:
        body = item.get("body") or ""
        issues.append(
            {
                "number": item.get("number"),
                "title": item.get("title", ""),
                "state": item.get("state", ""),
                "labels": [lb["name"] for lb in item.get("labels", [])],
                "created_at": item.get("created_at", ""),
                "comments_count": item.get("comments", 0),
                "url": item.get("html_url", ""),
                "snippet": _truncate(body, 300),
            }
        )

    return {"success": True, "data": issues, "error": None, "source_url": api_url}


# ---------------------------------------------------------------------------
# Tool: scrape_changelog
# ---------------------------------------------------------------------------


async def scrape_changelog(
    repo_or_url: str,
    nimble_api_key: str,
    nimble_base_url: str = _NIMBLE_BASE,
    max_entries: int = 5,
) -> dict:
    """
    Fetch changelog or release notes for a GitHub repository or direct URL.

    If given an "owner/repo" string, queries the GitHub Releases API (JSON)
    via Nimble. If given a direct URL, fetches it via Nimble and auto-detects
    whether the content is GitHub Releases JSON or a Markdown CHANGELOG.

    Args:
        repo_or_url: Either "owner/repo" (fetches GitHub Releases API)
                     or a direct URL to a CHANGELOG/releases page.
        nimble_api_key: Nimble API key.
        nimble_base_url: Nimble Web API base URL.
        max_entries: Maximum number of changelog entries to return.

    Returns:
        dict with keys:
            success (bool)
            data (list[dict]): Entries with version, date, title,
                body (≤500 chars), url.
            error (str | None)
            source_url (str): The URL that was fetched.
    """
    if not repo_or_url.startswith("http"):
        api_url = (
            f"https://api.github.com/repos/{repo_or_url}/releases"
            f"?per_page={max_entries}"
        )
        is_github_api = True
        repo_path = repo_or_url
    else:
        api_url = repo_or_url
        is_github_api = False
        repo_path = ""

    nimble_result = await _fetch_via_nimble(api_url, nimble_api_key, nimble_base_url)
    if not nimble_result["success"]:
        return {
            "success": False,
            "data": [],
            "error": nimble_result["error"],
            "source_url": api_url,
        }

    content = nimble_result["content"]
    data = _parse_json_content(content)

    if is_github_api:
        if not isinstance(data, list):
            # Rate limited or unexpected -- try HTML releases page
            if repo_path:
                html_url = f"https://github.com/{repo_path}/releases"
                html_result = await _fetch_via_nimble(
                    html_url, nimble_api_key, nimble_base_url
                )
                if html_result["success"]:
                    entries = _parse_releases_html(
                        html_result["content"], max_entries, repo_path
                    )
                    return {
                        "success": True,
                        "data": entries,
                        "error": None,
                        "source_url": html_url,
                    }
            return {"success": True, "data": [], "error": None, "source_url": api_url}

        entries = []
        for release in data[:max_entries]:
            entries.append(
                {
                    "version": release.get("tag_name", ""),
                    "date": release.get("published_at", ""),
                    "title": release.get("name", "") or release.get("tag_name", ""),
                    "body": _truncate(release.get("body", "") or "", 500),
                    "url": release.get("html_url", ""),
                }
            )
        return {"success": True, "data": entries, "error": None, "source_url": api_url}

    # Direct URL: JSON list (GitHub releases) or Markdown CHANGELOG
    if isinstance(data, list):
        entries = []
        for release in data[:max_entries]:
            entries.append(
                {
                    "version": release.get("tag_name", ""),
                    "date": release.get("published_at", ""),
                    "title": release.get("name", "") or release.get("tag_name", ""),
                    "body": _truncate(release.get("body", "") or "", 500),
                    "url": release.get("html_url", ""),
                }
            )
        return {"success": True, "data": entries, "error": None, "source_url": api_url}

    # Fall back to Markdown parsing
    entries = _parse_changelog_markdown(
        content if isinstance(content, str) else str(content),
        max_entries,
        api_url,
    )
    return {"success": True, "data": entries, "error": None, "source_url": api_url}


# ---------------------------------------------------------------------------
# Tool: search_stackoverflow
# ---------------------------------------------------------------------------


async def search_stackoverflow(
    query: str,
    nimble_api_key: str,
    nimble_base_url: str = _NIMBLE_BASE,
    max_results: int = 5,
) -> dict:
    """
    Search Stack Overflow via the Stack Exchange API, routed through Nimble.

    Routes through Nimble for consistency with the other tool functions.
    Nimble decompresses the SE API's GZIP response before returning it.

    Args:
        query: Search terms (e.g., "psycopg2 connection pool exhausted python").
        nimble_api_key: Nimble API key.
        nimble_base_url: Nimble Web API base URL.
        max_results: Maximum number of questions to return.

    Returns:
        dict with keys:
            success (bool)
            data (list[dict]): Questions with title, score, answer_count,
                is_answered, url, tags, accepted_answer_snippet (≤300 chars).
            error (str | None)
            source_url (str): The SE API URL queried.
    """
    api_url = (
        "https://api.stackexchange.com/2.3/search/advanced"
        f"?order=desc&sort=relevance"
        f"&q={urllib.parse.quote(query)}"
        f"&site=stackoverflow"
        f"&pagesize={max_results}"
        f"&filter=withbody"
    )

    nimble_result = await _fetch_via_nimble(api_url, nimble_api_key, nimble_base_url)
    if not nimble_result["success"]:
        return {
            "success": False,
            "data": [],
            "error": nimble_result["error"],
            "source_url": api_url,
        }

    data = _parse_json_content(nimble_result["content"])
    if not isinstance(data, dict):
        return {"success": True, "data": [], "error": None, "source_url": api_url}

    questions = []
    for item in data.get("items", [])[:max_results]:
        clean_body = _strip_html(item.get("body", ""))
        questions.append(
            {
                "title": item.get("title", ""),
                "score": item.get("score", 0),
                "answer_count": item.get("answer_count", 0),
                "is_answered": item.get("is_answered", False),
                "url": item.get("link", ""),
                "tags": item.get("tags", []),
                "accepted_answer_snippet": _truncate(clean_body, 300) if clean_body else None,
            }
        )

    return {
        "success": True,
        "data": questions,
        "error": None,
        "source_url": api_url,
    }
