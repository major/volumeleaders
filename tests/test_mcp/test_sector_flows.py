"""Tests for the sector_flows MCP tool."""

from __future__ import annotations

from functools import partial
from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pytest

_exceptions = import_module("volumeleaders._exceptions")
_tools = import_module("volumeleaders.mcp.tools.sector_flows_and_support")
_models = import_module("volumeleaders.models")

APIError = _exceptions.APIError
sector_flows_tool = partial(_tools.sector_flows_and_support, "flows")
SectorBreakdown = _models.SectorBreakdown


def test_sector_flows_success(
    mcp_context: object,
    sample_sector_breakdown_response: list[dict[str, Any]],
) -> None:
    """Validate sector_flows executes successfully and returns curated envelope."""
    client = mcp_context.lifespan_context.client  # type: ignore[attr-defined]
    client.post_json.return_value = sample_sector_breakdown_response

    result = sector_flows_tool(
        start_date="2026-08-12",
        end_date="2026-08-19",
        include_query=True,
        ctx=mcp_context,  # type: ignore[arg-type]
    )

    assert "data" in result
    assert "metadata" in result
    assert "query" in result
    assert len(result["data"]) > 0
    first = result["data"][0]
    assert "sector" in first
    assert "dollars" in first
    assert "market_share_pct" in first
    assert result["metadata"]["start_date"] == "2026-08-12"


def test_sector_flows_filter_sector(
    monkeypatch: pytest.MonkeyPatch,
    mcp_context: object,
    sample_sector_breakdown_response: list[dict[str, Any]],
) -> None:
    """Preserve the full market denominator and the default week after filtering."""
    client = mcp_context.lifespan_context.client  # type: ignore[attr-defined]
    client.post_json.return_value = sample_sector_breakdown_response
    monkeypatch.setattr(_tools, "one_week_ago_date_string", lambda: "2026-08-12")
    monkeypatch.setattr(_tools, "today_date_string", lambda: "2026-08-19")

    filtered = sector_flows_tool(
        sectors=" technology, BONDS ",
        include_query=True,
        ctx=mcp_context,  # type: ignore[arg-type]
    )
    all_flows = sector_flows_tool(ctx=mcp_context)  # type: ignore[arg-type]

    target_sectors = {"Technology", "Bonds"}
    assert {row["sector"] for row in filtered["data"]} == target_sectors
    assert filtered["data"] == [
        row for row in all_flows["data"] if row["sector"] in target_sectors
    ]
    assert filtered["query"] == {
        "start_date": "2026-08-12",
        "end_date": "2026-08-19",
        "sectors": " technology, BONDS ",
    }


def test_sector_flows_api_error_warning(
    mcp_context: object,
) -> None:
    """Validate sector_flows captures non-auth API error in warnings."""
    client = mcp_context.lifespan_context.client  # type: ignore[attr-defined]
    client.post_json.side_effect = APIError("Backend timeout", status_code=500)

    result = sector_flows_tool(ctx=mcp_context)  # type: ignore[arg-type]
    assert result["data"] == []
    assert "warnings" in result
    assert len(result["warnings"]) > 0
