"""Test the names and input schemas published through MCP discovery."""

from importlib import import_module
from unittest.mock import Mock

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

_server = import_module("volumeleaders.mcp")
_utils = import_module("volumeleaders.mcp.utils")
_api_client = import_module("volumeleaders._client")
_exceptions = import_module("volumeleaders._exceptions")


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
        "sector_flows_and_support",
        "sector_rotation_rrg",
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

    sector_schema = tools["sector_flows_and_support"].input_schema
    assert sector_schema["required"] == ["view"]
    assert sector_schema["properties"]["view"]["enum"] == ["flows", "support_scores"]
    client_factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "view\n  Missing required argument"),
        ({"view": "unknown"}, "flows.*support_scores"),
        (
            {"view": "flows", "date": "2026-08-19", "start_date": "2026-08-12"},
            "Use date or a date range",
        ),
        (
            {"view": "support_scores", "date": "2026-08-19", "end_date": "2026-08-19"},
            "Use date or a date range",
        ),
    ],
)
async def test_invalid_sector_arguments(
    client_factory: Mock,
    arguments: dict[str, str],
    message: str,
) -> None:
    """Reject missing or invalid views and mutually exclusive dates."""
    async with Client(_server.mcp) as client:
        with pytest.raises(ToolError, match=message):
            await client.call_tool("sector_flows_and_support", arguments)

    client_factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("view", "fixture", "endpoint", "date_key", "field"),
    [
        (
            "flows",
            "sample_sector_breakdown_response",
            "/SectorBreakdown/GetSectorBreakdown",
            "20260819",
            "market_share_pct",
        ),
        (
            "support_scores",
            "sample_supply_demand_areas_response",
            "/SectorBreakdown/GetAutomatedSupplyAndDemandAreas",
            20260819,
            "support_median_pct",
        ),
    ],
)
async def test_sector_view_transport(
    client_factory: Mock,
    request: pytest.FixtureRequest,
    view: str,
    fixture: str,
    endpoint: str,
    date_key: str | int,
    field: str,
) -> None:
    """Send each sector view to its own endpoint with equal single-date bounds."""
    api = Mock(spec=_api_client.VolumeLeadersClient)
    api.post_json.return_value = [
        row
        for row in request.getfixturevalue(fixture)
        if row["DateKey"] == int(date_key)
    ]
    client_factory.side_effect = None
    client_factory.return_value = api

    async with Client(_server.mcp) as client:
        result = await client.call_tool(
            "sector_flows_and_support",
            {"view": view, "date": "2026-08-19", "include_query": True},
        )

    api.post_json.assert_called_once_with(
        endpoint,
        {"StartDateKey": date_key, "EndDateKey": date_key},
    )
    api.post_datatables.assert_not_called()
    api.post_form.assert_not_called()
    assert result.data is not None
    assert field in result.data["data"][0]
    assert result.data["query"]["start_date"] == "2026-08-19"
    assert result.data["query"]["end_date"] == "2026-08-19"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "arguments", "method"),
    [
        ("trade_clusters", {}, "post_datatables"),
        ("trade_clusters", {"kind": "bombs"}, "post_datatables"),
        ("sector_flows_and_support", {"view": "flows"}, "post_json"),
        ("sector_flows_and_support", {"view": "support_scores"}, "post_json"),
    ],
)
async def test_consolidated_tools_propagate_auth_errors(
    client_factory: Mock,
    tool: str,
    arguments: dict[str, str],
    method: str,
) -> None:
    """Do not disguise authentication errors as empty successful responses."""
    api = Mock(spec=_api_client.VolumeLeadersClient)
    getattr(api, method).side_effect = _exceptions.APIError(
        "Session expired",
        status_code=401,
    )
    client_factory.side_effect = None
    client_factory.return_value = api

    async with Client(_server.mcp) as client:
        with pytest.raises(ToolError, match="Session expired"):
            await client.call_tool(tool, arguments)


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
