"""
tests/test_tools/test_nimble_tool.py

Unit tests for agentsre/tools/nimble_tool.py.

All HTTP calls are mocked with pytest-httpx. No real API keys or network
access required. Tests verify Nimble request construction, response parsing
across multiple response shapes, JSON/HTML/Markdown parsing, truncation,
and error handling.
"""

import base64
import json

import httpx
from pytest_httpx import HTTPXMock

from agentsre.tools.nimble_tool import (
    _build_nimble_headers,
    _extract_content,
    _fetch_via_nimble,
    _parse_changelog_markdown,
    scrape_changelog,
    scrape_github_issues,
    search_stackoverflow,
)

NIMBLE_URL = "https://api.webit.live/api/v1/realtime/web"

# ---------------------------------------------------------------------------
# Shared mock helpers
# ---------------------------------------------------------------------------


def _nimble_wrap(payload: object) -> dict:
    """Wrap a payload as the body string inside a Nimble API response."""
    return {"result": {"body": json.dumps(payload)}}


def _nimble_raw(text: str) -> dict:
    """Wrap raw text (e.g., Markdown) as a Nimble API response."""
    return {"result": {"body": text}}


# ---------------------------------------------------------------------------
# Realistic mock data
# ---------------------------------------------------------------------------

MOCK_GH_ISSUES = {
    "total_count": 2,
    "items": [
        {
            "number": 847,
            "title": "Connection pool leak in async mode",
            "state": "open",
            "labels": [{"name": "bug"}, {"name": "high-priority"}],
            "created_at": "2026-05-01T10:30:00Z",
            "comments": 12,
            "html_url": "https://github.com/org/pg-driver/issues/847",
            "body": "Connections are not returned to the pool. " + "x" * 400,
        },
        {
            "number": 823,
            "title": "Pool size not respected in async mode",
            "state": "closed",
            "labels": [{"name": "fixed"}],
            "created_at": "2026-04-15T08:00:00Z",
            "comments": 3,
            "html_url": "https://github.com/org/pg-driver/issues/823",
            "body": "max_pool_size config is ignored.",
        },
    ],
}

MOCK_GH_RELEASES = [
    {
        "tag_name": "v4.2.2",
        "published_at": "2026-05-10T00:00:00Z",
        "name": "v4.2.2 - Connection pool fix",
        "body": "## Bug Fixes\n- Fixed pool leak in async mode",
        "html_url": "https://github.com/org/pg-driver/releases/tag/v4.2.2",
    },
    {
        "tag_name": "v4.2.1",
        "published_at": "2026-04-01T00:00:00Z",
        "name": "v4.2.1 - Patch release",
        "body": "Minor fixes.",
        "html_url": "https://github.com/org/pg-driver/releases/tag/v4.2.1",
    },
]

MOCK_SE_RESPONSE = {
    "items": [
        {
            "question_id": 12345,
            "title": "psycopg2 connection pool exhausted",
            "score": 42,
            "answer_count": 3,
            "is_answered": True,
            "link": "https://stackoverflow.com/questions/12345/psycopg2",
            "tags": ["python", "psycopg2", "postgresql"],
            "body": "<p>When using <code>psycopg2</code> pool, connections are exhausted.</p>",
        },
        {
            "question_id": 99999,
            "title": "How to configure pool size",
            "score": 5,
            "answer_count": 1,
            "is_answered": False,
            "link": "https://stackoverflow.com/questions/99999/pool-size",
            "tags": ["python", "postgresql"],
            "body": "<p>How do I set pool size?</p>",
        },
    ],
    "has_more": False,
}


# ---------------------------------------------------------------------------
# _build_nimble_headers
# ---------------------------------------------------------------------------


class TestBuildNimbleHeaders:
    def test_creates_basic_auth_header(self):
        headers = _build_nimble_headers("my-api-key")
        assert headers["Authorization"].startswith("Basic ")
        encoded = headers["Authorization"].split(" ", 1)[1]
        decoded = base64.b64decode(encoded).decode()
        assert decoded == "my-api-key:"

    def test_includes_content_type(self):
        headers = _build_nimble_headers("key")
        assert headers["Content-Type"] == "application/json"

    def test_empty_password_in_credentials(self):
        headers = _build_nimble_headers("abc123")
        encoded = headers["Authorization"].split(" ", 1)[1]
        decoded = base64.b64decode(encoded).decode()
        # Format must be "api_key:" (colon at the end, no password)
        assert decoded.endswith(":")
        assert decoded.startswith("abc123")


# ---------------------------------------------------------------------------
# _extract_content
# ---------------------------------------------------------------------------


class TestExtractContent:
    def test_result_body(self):
        assert _extract_content({"result": {"body": "hello"}}) == "hello"

    def test_result_html_content(self):
        assert _extract_content({"result": {"html_content": "hello"}}) == "hello"

    def test_result_is_string(self):
        assert _extract_content({"result": "hello"}) == "hello"

    def test_top_level_html_content(self):
        assert _extract_content({"html_content": "hello"}) == "hello"

    def test_top_level_body(self):
        assert _extract_content({"body": "hello"}) == "hello"

    def test_unexpected_shape_returns_string_repr(self):
        data = {"foo": "bar", "baz": 42}
        result = _extract_content(data)
        assert isinstance(result, str)
        assert "foo" in result


# ---------------------------------------------------------------------------
# _fetch_via_nimble
# ---------------------------------------------------------------------------


class TestFetchViaNimble:
    async def test_constructs_correct_request(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=NIMBLE_URL,
            json={"result": {"body": "page content"}},
        )

        result = await _fetch_via_nimble(
            url="https://example.com",
            nimble_api_key="my-key",
            nimble_base_url=NIMBLE_URL,
        )

        assert result["success"] is True
        assert result["content"] == "page content"
        assert result["error"] is None

        request = httpx_mock.get_requests()[0]
        body = json.loads(request.content)
        assert body["url"] == "https://example.com"
        assert body["render"] is False
        assert body["country"] == "US"
        assert body["locale"] == "en"
        # Auth header must be Basic
        assert request.headers["Authorization"].startswith("Basic ")

    async def test_timeout_returns_error(self, httpx_mock: HTTPXMock):
        httpx_mock.add_exception(
            httpx.ReadTimeout("timed out"),
            url=NIMBLE_URL,
        )

        result = await _fetch_via_nimble(
            url="https://example.com",
            nimble_api_key="key",
            nimble_base_url=NIMBLE_URL,
        )

        assert result["success"] is False
        assert "timed out" in result["error"].lower()
        assert result["content"] == ""

    async def test_http_403_returns_error(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=NIMBLE_URL,
            status_code=403,
            text="Forbidden",
        )

        result = await _fetch_via_nimble(
            url="https://example.com",
            nimble_api_key="bad-key",
            nimble_base_url=NIMBLE_URL,
        )

        assert result["success"] is False
        assert "403" in result["error"]


# ---------------------------------------------------------------------------
# scrape_github_issues
# ---------------------------------------------------------------------------


class TestScrapeGithubIssues:
    async def test_parses_github_api_json(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, json=_nimble_wrap(MOCK_GH_ISSUES)
        )

        result = await scrape_github_issues(
            repo="org/pg-driver",
            search_query="connection pool",
            nimble_api_key="key",
        )

        assert result["success"] is True
        assert len(result["data"]) == 2
        issue = result["data"][0]
        assert issue["number"] == 847
        assert issue["title"] == "Connection pool leak in async mode"
        assert issue["state"] == "open"
        assert issue["labels"] == ["bug", "high-priority"]
        assert issue["comments_count"] == 12
        assert issue["url"] == "https://github.com/org/pg-driver/issues/847"
        assert "github.com" in result["source_url"]

    async def test_truncates_snippet_to_300_chars(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, json=_nimble_wrap(MOCK_GH_ISSUES)
        )

        result = await scrape_github_issues(
            repo="org/pg-driver",
            search_query="connection pool",
            nimble_api_key="key",
        )

        assert result["success"] is True
        # First issue body is > 300 chars (padded with 400 x's)
        assert len(result["data"][0]["snippet"]) <= 300
        assert result["data"][0]["snippet"].endswith("...")

    async def test_empty_items_returns_empty_list(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=NIMBLE_URL,
            json=_nimble_wrap({"total_count": 0, "items": []}),
        )

        result = await scrape_github_issues(
            repo="org/pg-driver",
            search_query="nonexistent query xyz",
            nimble_api_key="key",
        )

        assert result["success"] is True
        assert result["data"] == []
        assert result["error"] is None

    async def test_nimble_http_error_returns_failure(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, status_code=401, text="Unauthorized"
        )

        result = await scrape_github_issues(
            repo="org/pg-driver",
            search_query="connection pool",
            nimble_api_key="bad-key",
        )

        assert result["success"] is False
        assert "401" in result["error"]
        assert result["data"] == []

    async def test_constructs_github_api_url(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, json=_nimble_wrap(MOCK_GH_ISSUES)
        )

        await scrape_github_issues(
            repo="psycopg/psycopg2",
            search_query="pool leak",
            nimble_api_key="key",
        )

        request = httpx_mock.get_requests()[0]
        body = json.loads(request.content)
        assert "api.github.com/search/issues" in body["url"]
        assert "repo:psycopg" in body["url"]

    async def test_github_rate_limit_falls_back_to_html(self, httpx_mock: HTTPXMock):
        # First call returns a rate-limit message (no "items" key)
        httpx_mock.add_response(
            method="POST",
            url=NIMBLE_URL,
            json=_nimble_wrap({"message": "API rate limit exceeded"}),
        )
        # Fallback HTML call returns an empty page (no parseable issues)
        httpx_mock.add_response(
            method="POST",
            url=NIMBLE_URL,
            json=_nimble_raw("<html><body>No results</body></html>"),
        )

        result = await scrape_github_issues(
            repo="org/pg-driver",
            search_query="pool",
            nimble_api_key="key",
        )

        assert result["success"] is True
        # Two Nimble calls made: API + HTML fallback
        assert len(httpx_mock.get_requests()) == 2


# ---------------------------------------------------------------------------
# scrape_changelog
# ---------------------------------------------------------------------------


class TestScrapeChangelog:
    async def test_owner_repo_calls_github_releases_api(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, json=_nimble_wrap(MOCK_GH_RELEASES)
        )

        result = await scrape_changelog(
            repo_or_url="org/pg-driver",
            nimble_api_key="key",
        )

        assert result["success"] is True
        assert len(result["data"]) == 2
        entry = result["data"][0]
        assert entry["version"] == "v4.2.2"
        assert entry["title"] == "v4.2.2 - Connection pool fix"
        assert "pool leak" in entry["body"].lower()

        request = httpx_mock.get_requests()[0]
        body = json.loads(request.content)
        assert "api.github.com/repos/org/pg-driver/releases" in body["url"]

    async def test_direct_url_passed_to_nimble_as_is(self, httpx_mock: HTTPXMock):
        direct_url = "https://raw.githubusercontent.com/org/pg-driver/main/CHANGELOG.md"
        httpx_mock.add_response(
            method="POST",
            url=NIMBLE_URL,
            json=_nimble_raw("## 1.2.3 - 2024-01-01\n\nFixed pool leak."),
        )

        result = await scrape_changelog(
            repo_or_url=direct_url,
            nimble_api_key="key",
        )

        assert result["success"] is True
        assert result["source_url"] == direct_url

        request = httpx_mock.get_requests()[0]
        body = json.loads(request.content)
        assert body["url"] == direct_url

    async def test_parses_markdown_changelog(self, httpx_mock: HTTPXMock):
        markdown = (
            "## 1.2.3 - 2024-01-01\n\nFixed the pool bug.\n\n"
            "## 1.2.2 - 2023-12-01\n\nAdded feature."
        )
        httpx_mock.add_response(
            method="POST",
            url=NIMBLE_URL,
            json=_nimble_raw(markdown),
        )

        result = await scrape_changelog(
            repo_or_url="https://example.com/CHANGELOG.md",
            nimble_api_key="key",
        )

        assert result["success"] is True
        assert len(result["data"]) >= 2
        assert result["data"][0]["version"] == "1.2.3"
        assert result["data"][0]["date"] == "2024-01-01"
        assert "pool bug" in result["data"][0]["body"]

    async def test_truncates_release_body_to_500_chars(self, httpx_mock: HTTPXMock):
        long_releases = [
            {
                "tag_name": "v1.0.0",
                "published_at": "2024-01-01T00:00:00Z",
                "name": "v1.0.0",
                "body": "x" * 1000,
                "html_url": "https://github.com/org/repo/releases/tag/v1.0.0",
            }
        ]
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, json=_nimble_wrap(long_releases)
        )

        result = await scrape_changelog(repo_or_url="org/repo", nimble_api_key="key")

        assert result["success"] is True
        assert len(result["data"][0]["body"]) <= 500
        assert result["data"][0]["body"].endswith("...")

    async def test_nimble_failure_returns_error(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, status_code=503, text="Service Unavailable"
        )

        result = await scrape_changelog(repo_or_url="org/repo", nimble_api_key="key")

        assert result["success"] is False
        assert "503" in result["error"]


# ---------------------------------------------------------------------------
# search_stackoverflow
# ---------------------------------------------------------------------------


class TestSearchStackOverflow:
    async def test_parses_se_api_response(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, json=_nimble_wrap(MOCK_SE_RESPONSE)
        )

        result = await search_stackoverflow(
            query="psycopg2 connection pool exhausted",
            nimble_api_key="key",
        )

        assert result["success"] is True
        assert len(result["data"]) == 2
        q = result["data"][0]
        assert q["title"] == "psycopg2 connection pool exhausted"
        assert q["score"] == 42
        assert q["answer_count"] == 3
        assert q["is_answered"] is True
        assert "psycopg2" in q["tags"]
        assert q["url"] == "https://stackoverflow.com/questions/12345/psycopg2"

    async def test_strips_html_tags_from_body(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, json=_nimble_wrap(MOCK_SE_RESPONSE)
        )

        result = await search_stackoverflow(
            query="psycopg2 connection pool",
            nimble_api_key="key",
        )

        assert result["success"] is True
        snippet = result["data"][0]["accepted_answer_snippet"]
        assert snippet is not None
        assert "<p>" not in snippet
        assert "<code>" not in snippet
        assert "psycopg2" in snippet

    async def test_empty_items_returns_empty_list(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST",
            url=NIMBLE_URL,
            json=_nimble_wrap({"items": [], "has_more": False}),
        )

        result = await search_stackoverflow(
            query="completely unique xyz123",
            nimble_api_key="key",
        )

        assert result["success"] is True
        assert result["data"] == []
        assert result["error"] is None

    async def test_nimble_timeout_returns_failure(self, httpx_mock: HTTPXMock):
        httpx_mock.add_exception(
            httpx.ReadTimeout("timed out"),
            url=NIMBLE_URL,
        )

        result = await search_stackoverflow(
            query="test query",
            nimble_api_key="key",
        )

        assert result["success"] is False
        assert "timed out" in result["error"].lower()
        assert result["data"] == []

    async def test_constructs_se_api_url_via_nimble(self, httpx_mock: HTTPXMock):
        httpx_mock.add_response(
            method="POST", url=NIMBLE_URL, json=_nimble_wrap(MOCK_SE_RESPONSE)
        )

        await search_stackoverflow(
            query="connection pool leak",
            nimble_api_key="key",
        )

        request = httpx_mock.get_requests()[0]
        body = json.loads(request.content)
        assert "api.stackexchange.com" in body["url"]
        assert "stackoverflow" in body["url"]
        assert "connection+pool+leak" in body["url"] or "connection%20pool%20leak" in body["url"]


# ---------------------------------------------------------------------------
# _parse_changelog_markdown (unit tests for the parser itself)
# ---------------------------------------------------------------------------


class TestParseChangelogMarkdown:
    def test_parses_standard_semver_headings(self):
        md = "## 1.2.3 - 2024-01-01\n\nFix pool leak.\n\n## 1.2.2 - 2023-12-01\n\nOther fix."
        entries = _parse_changelog_markdown(md, 5, "https://example.com/CHANGELOG.md")
        assert len(entries) == 2
        assert entries[0]["version"] == "1.2.3"
        assert entries[0]["date"] == "2024-01-01"
        assert entries[0]["body"] == "Fix pool leak."

    def test_parses_bracketed_versions(self):
        md = "## [2.0.0] - 2025-03-15\n\nMajor release."
        entries = _parse_changelog_markdown(md, 5, "https://example.com")
        assert len(entries) == 1
        assert entries[0]["version"] == "2.0.0"
        assert entries[0]["date"] == "2025-03-15"

    def test_respects_max_entries(self):
        md = "\n\n".join(
            f"## 1.0.{i} - 2024-0{i+1}-01\n\nChange {i}." for i in range(5)
        )
        entries = _parse_changelog_markdown(md, 2, "https://example.com")
        assert len(entries) == 2

    def test_no_headings_returns_empty(self):
        md = "This changelog has no version headings yet."
        entries = _parse_changelog_markdown(md, 5, "https://example.com")
        assert entries == []
