"""
tests/test_tools/test_clickhouse_tool.py

Unit tests for agentsre/tools/clickhouse_tool.py.
Uses mocks to test without a live ClickHouse or OpenAI connection.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from clickhouse_connect.driver.exceptions import Error as ClickHouseError

from agentsre.tools.clickhouse_tool import (
    get_clickhouse_client,
    get_runbook,
    search_similar_incidents,
)


class TestGetClickhouseClient:
    """Tests for get_clickhouse_client factory."""

    @patch("agentsre.tools.clickhouse_tool.clickhouse_connect")
    def test_returns_client_on_success(self, mock_cc):
        mock_client = MagicMock()
        mock_cc.get_client.return_value = mock_client
        client = get_clickhouse_client(host="localhost", port=8123)
        assert client is mock_client
        mock_client.command.assert_called_once_with("SELECT 1")

    @patch("agentsre.tools.clickhouse_tool.clickhouse_connect")
    def test_raises_on_connection_failure(self, mock_cc):
        mock_cc.get_client.side_effect = ClickHouseError("Connection refused")
        with pytest.raises(ClickHouseError):
            get_clickhouse_client(host="badhost", port=9999)


class TestSearchSimilarIncidents:
    """Tests for search_similar_incidents."""

    @pytest.mark.asyncio
    @patch("agentsre.tools.clickhouse_tool.generate_embedding", new_callable=AsyncMock)
    async def test_returns_formatted_results(self, mock_embed):
        mock_embed.return_value = [0.1] * 1536

        test_id = uuid.uuid4()
        mock_client = MagicMock()
        mock_result = MagicMock()
        mock_result.result_rows = [
            (test_id, "payment-service", "P1", "pool leak", "desc",
             "root cause", "resolution", 45, ["db"], 0.1234),
        ]
        mock_client.query.return_value = mock_result

        results = await search_similar_incidents(
            description="connection pool issue",
            client=mock_client,
            api_key="test-key",
            database="agentsre",
        )

        assert len(results) == 1
        assert results[0]["service"] == "payment-service"
        assert results[0]["similarity_score"] == 0.1234
        assert results[0]["id"] == str(test_id)

    @pytest.mark.asyncio
    @patch("agentsre.tools.clickhouse_tool.generate_embedding", new_callable=AsyncMock)
    async def test_returns_empty_list_on_no_results(self, mock_embed):
        mock_embed.return_value = [0.1] * 1536
        mock_client = MagicMock()
        mock_result = MagicMock()
        mock_result.result_rows = []
        mock_client.query.return_value = mock_result

        results = await search_similar_incidents(
            description="something unique",
            client=mock_client,
            api_key="test-key",
        )
        assert results == []

    @pytest.mark.asyncio
    @patch("agentsre.tools.clickhouse_tool.generate_embedding", new_callable=AsyncMock)
    async def test_returns_error_on_clickhouse_failure(self, mock_embed):
        mock_embed.return_value = [0.1] * 1536
        mock_client = MagicMock()
        mock_client.query.side_effect = ClickHouseError("timeout")

        results = await search_similar_incidents(
            description="test",
            client=mock_client,
            api_key="test-key",
        )
        assert len(results) == 1
        assert "error" in results[0]

    @pytest.mark.asyncio
    @patch("agentsre.tools.clickhouse_tool.generate_embedding", new_callable=AsyncMock)
    async def test_returns_error_on_embedding_failure(self, mock_embed):
        mock_embed.side_effect = Exception("API error")
        mock_client = MagicMock()

        results = await search_similar_incidents(
            description="test",
            client=mock_client,
            api_key="bad-key",
        )
        assert len(results) == 1
        assert "error" in results[0]


class TestGetRunbook:
    """Tests for get_runbook."""

    @pytest.mark.asyncio
    async def test_returns_none_when_not_found(self):
        mock_client = MagicMock()
        mock_result = MagicMock()
        mock_result.result_rows = []
        mock_client.query.return_value = mock_result

        result = await get_runbook(
            incident_id=str(uuid.uuid4()),
            client=mock_client,
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_runbook_when_found(self):
        rb_id = uuid.uuid4()
        mock_client = MagicMock()
        mock_result = MagicMock()
        mock_result.result_rows = [
            (rb_id, "Fix pool leak", ["step1", "step2"], ["cmd1"], True),
        ]
        mock_client.query.return_value = mock_result

        result = await get_runbook(
            incident_id=str(uuid.uuid4()),
            client=mock_client,
        )
        assert result is not None
        assert result["title"] == "Fix pool leak"
        assert result["steps"] == ["step1", "step2"]
        assert result["verified"] is True

    @pytest.mark.asyncio
    async def test_returns_error_on_failure(self):
        mock_client = MagicMock()
        mock_client.query.side_effect = ClickHouseError("connection lost")

        result = await get_runbook(
            incident_id=str(uuid.uuid4()),
            client=mock_client,
        )
        assert "error" in result
