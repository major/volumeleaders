"""Test the names and input schemas published through MCP discovery."""

from importlib import import_module
from unittest.mock import Mock

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

_server = import_module("volumeleaders.mcp")
_utils = import_module("volumeleaders.mcp.utils")


@pytest.fixture
def client_factory(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Detect any attempt to construct an API client without valid arguments."""
    factory = Mock(side_effect=AssertionError("Unexpected API client construction"))
    monkeypatch.setattr(_utils, "VolumeLeadersClient", factory)
    return factory


@pytest.mark.asyncio
async def test_published_catalog(client_factory: Mock) -> None:
    """Publish exactly the supported tools without resolving authentication."""
    async with Client(_server.mcp) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}

    assert tools.keys() == {
        "dark_pool_profile",
        "institutional_outliers",
        "sector_factors",
        "sector_flows",
        "sector_rotation_rrg",
        "sector_support_scores",
        "sector_themes",
        "trade_clusters",
        "trade_level_touches",
        "trade_levels",
        "trades",
    }
    for tool in tools.values():
        assert tool.description
        assert "ctx" not in tool.input_schema["properties"]

    cluster_schema = tools["trade_clusters"].input_schema
    selector = cluster_schema["properties"]["kind"]
    assert selector["enum"] == ["standard", "bombs"]
    assert selector["default"] == "standard"
    assert "kind" not in cluster_schema.get("required", [])
    client_factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"kind": "unknown"}, "standard.*bombs"),
        ({"max_results": 0}, "greater than or equal to 1"),
        ({"max_results": 501}, "less than or equal to 500"),
        ({"start_date": "2026-04-01"}, "only for bombs"),
        (
            {"kind": "bombs", "date": "2026-04-01", "end_date": "2026-04-02"},
            "Use date or a date range",
        ),
    ],
)
async def test_invalid_cluster_arguments(
    client_factory: Mock,
    arguments: dict[str, str | int],
    message: str,
) -> None:
    """Reject invalid selectors, bounds, and date combinations before API access."""
    async with Client(_server.mcp) as client:
        with pytest.raises(ToolError, match=message):
            await client.call_tool("trade_clusters", arguments)

    client_factory.assert_not_called()
