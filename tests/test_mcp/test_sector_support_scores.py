"""Tests for the sector_support_scores MCP tool."""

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
sector_support_scores_tool = partial(_tools.sector_flows_and_support, "support_scores")
SupplyDemandArea = _models.SupplyDemandArea


def test_sector_support_scores_success(
    mcp_context: object,
    sample_supply_demand_areas_response: list[dict[str, Any]],
) -> None:
    """Validate sector_support_scores returns curated statistical summary."""
    client = mcp_context.lifespan_context.client  # type: ignore[attr-defined]
    client.post_json.return_value = sample_supply_demand_areas_response

    result = sector_support_scores_tool(
        start_date="2026-08-12",
        end_date="2026-08-19",
        include_query=True,
        ctx=mcp_context,  # type: ignore[arg-type]
    )

    assert "data" in result
    assert "metadata" in result
    assert "query" in result
    assert len(result["data"]) == len(sample_supply_demand_areas_response)
    assert result["query"]["date"] == ""
    first = result["data"][0]
    assert "sector" in first
    assert "support_median_pct" in first
    assert "bias" in first


def test_sector_support_scores_latest_date_default(
    monkeypatch: pytest.MonkeyPatch,
    mcp_context: object,
    sample_supply_demand_areas_response: list[dict[str, Any]],
) -> None:
    """Validate sector_support_scores defaults to latest date snapshot."""
    client = mcp_context.lifespan_context.client  # type: ignore[attr-defined]
    client.post_json.return_value = sample_supply_demand_areas_response
    monkeypatch.setattr(_tools, "one_week_ago_date_string", lambda: "2026-08-12")
    monkeypatch.setattr(_tools, "today_date_string", lambda: "2026-08-19")

    result = sector_support_scores_tool(ctx=mcp_context)  # type: ignore[arg-type]
    dates = {r["date"] for r in result["data"]}
    assert dates == {"2026-08-19"}
    client.post_json.assert_called_once_with(
        "/SectorBreakdown/GetAutomatedSupplyAndDemandAreas",
        {"StartDateKey": 20260812, "EndDateKey": 20260819},
    )


def test_sector_support_scores_filter_sectors(
    mcp_context: object,
    sample_supply_demand_areas_response: list[dict[str, Any]],
) -> None:
    """Validate sector_support_scores filters by sector names."""
    client = mcp_context.lifespan_context.client  # type: ignore[attr-defined]
    client.post_json.return_value = sample_supply_demand_areas_response

    result = sector_support_scores_tool(
        sectors=" communication services ",
        ctx=mcp_context,  # type: ignore[arg-type]
    )

    assert {item["sector"] for item in result["data"]} == {"Communication Services"}


def test_sector_support_scores_error_handling(
    mcp_context: object,
) -> None:
    """Validate error handling on API failure."""
    client = mcp_context.lifespan_context.client  # type: ignore[attr-defined]
    client.post_json.side_effect = APIError("Server error", status_code=500)

    result = sector_support_scores_tool(ctx=mcp_context)  # type: ignore[arg-type]
    assert result["data"] == []
    assert "warnings" in result
