"""MCP tool for institutional sector flows and support scores."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastmcp.dependencies import CurrentContext
from pydantic import Field

from volumeleaders._exceptions import APIError
from volumeleaders.endpoints.sector import get_sector_breakdown, get_supply_demand_areas
from volumeleaders.mcp import mcp
from volumeleaders.mcp.utils import (
    capture_non_auth_error,
    count_rows,
    format_datekey_to_iso,
    format_dollars,
    one_week_ago_date_string,
    resolve_client,
    today_date_string,
    validate_date_choice,
)

_DEFAULT_CONTEXT = CurrentContext()
_STRONG_SUPPORT_THRESHOLD = 6.0
_MODERATE_SUPPORT_THRESHOLD = 3.0

if TYPE_CHECKING:
    from fastmcp import Context

    from volumeleaders._client import VolumeLeadersClient
    from volumeleaders.models import SectorBreakdown, SupplyDemandArea


def _parse_filter_set(filter_str: str) -> set[str]:
    """Parse a comma-separated filter string into a case-folded set."""
    if not filter_str.strip():
        return set()
    return {s.strip().casefold() for s in filter_str.split(",") if s.strip()}


def _curate_sector_flow(
    item: SectorBreakdown,
    daily_total: float,
) -> dict[str, Any]:
    """Curate a single sector breakdown record for MCP consumption."""
    share_pct = round((item.dollars / daily_total) * 100, 1) if daily_total > 0 else 0.0
    return {
        "date": format_datekey_to_iso(item.date_key),
        "sector": item.sector,
        "dollars": format_dollars(item.dollars),
        "market_share_pct": share_pct,
    }


def _fetch_sector_flows(
    client: VolumeLeadersClient,
    start_date: str,
    end_date: str,
    warnings: list[str],
) -> list[SectorBreakdown]:
    """Fetch raw sector breakdown rows with error capture."""
    try:
        return get_sector_breakdown(
            client,
            start_date=start_date,
            end_date=end_date,
        )
    except APIError as error:
        capture_non_auth_error(warnings, "Failed to fetch sector flows", error)
        return []


def _compute_daily_totals(rows: list[SectorBreakdown]) -> dict[int, float]:
    """Sum total dollar volume per date key across all sectors."""
    totals: dict[int, float] = {}
    for r in rows:
        totals[r.date_key] = totals.get(r.date_key, 0.0) + r.dollars
    return totals


def _sector_flows(
    client: VolumeLeadersClient,
    start_date: str,
    end_date: str,
    sectors: str,
    *,
    include_query: bool,
) -> dict[str, Any]:
    """Scan institutional dollar volume flows and market share across sectors."""
    warnings: list[str] = []

    raw_rows = _fetch_sector_flows(client, start_date, end_date, warnings)
    daily_totals = _compute_daily_totals(raw_rows)
    sector_set = _parse_filter_set(sectors)

    curated = [
        _curate_sector_flow(r, daily_totals.get(r.date_key, 0.0))
        for r in raw_rows
        if not sector_set or r.sector.casefold() in sector_set
    ]

    envelope: dict[str, Any] = {
        "data": curated,
        "metadata": {
            "records_count": count_rows(curated),
            "dates_count": len({row["date"] for row in curated}),
            "sectors_count": len({row["sector"] for row in curated}),
            "start_date": start_date,
            "end_date": end_date,
        },
    }

    if include_query:
        envelope["query"] = {
            "start_date": start_date,
            "end_date": end_date,
            "sectors": sectors,
        }

    if warnings:
        envelope["warnings"] = warnings

    return envelope


def _classify_support_bias(median_score: float) -> str:
    """Classify the institutional support bias based on median score."""
    if median_score >= _STRONG_SUPPORT_THRESHOLD:
        return "Strong Support"
    if median_score >= _MODERATE_SUPPORT_THRESHOLD:
        return "Moderate Support"
    return "Supply Overhead"


def _curate_support_area(area: SupplyDemandArea) -> dict[str, Any]:
    """Curate a single sector supply/demand area record for MCP consumption."""
    median = round(area.median_pct_levels_below_latest_close, 1)
    return {
        "sector": area.sector,
        "date": format_datekey_to_iso(area.date_key),
        "ticker_count": area.ticker_count,
        "support_median_pct": median,
        "support_avg_pct": round(area.avg_pct_levels_below_latest_close, 1),
        "support_q1_pct": round(area.first_quartile_pct_levels_below_latest_close, 1),
        "support_q3_pct": round(area.third_quartile_pct_levels_below_latest_close, 1),
        "support_range": (
            f"{round(area.min_pct_levels_below_latest_close, 1)}% - "
            f"{round(area.max_pct_levels_below_latest_close, 1)}%"
        ),
        "bias": _classify_support_bias(median),
    }


def _fetch_support_areas(
    client: VolumeLeadersClient,
    start_date: str,
    end_date: str,
    warnings: list[str],
) -> list[SupplyDemandArea]:
    """Fetch raw supply and demand areas with error capture."""
    try:
        return get_supply_demand_areas(client, start_date=start_date, end_date=end_date)
    except APIError as error:
        capture_non_auth_error(warnings, "Failed to fetch supply demand areas", error)
        return []


def _filter_support_rows(
    raw_rows: list[SupplyDemandArea],
    *,
    is_explicit_query: bool,
    sector_set: set[str],
) -> list[SupplyDemandArea]:
    """Slice to the latest date by default and then filter by sector names."""
    rows = raw_rows
    if not is_explicit_query and rows:
        latest_date_key = max(r.date_key for r in rows)
        rows = [r for r in rows if r.date_key == latest_date_key]

    if not sector_set:
        return rows
    return [r for r in rows if r.sector.casefold() in sector_set]


def _sector_support_scores(  # noqa: PLR0913
    client: VolumeLeadersClient,
    date: str,
    start_date: str,
    end_date: str,
    sectors: str,
    *,
    is_explicit_query: bool,
    include_query: bool,
) -> dict[str, Any]:
    """Analyze automated supply and demand support score distributions."""
    warnings: list[str] = []
    raw_rows = _fetch_support_areas(client, start_date, end_date, warnings)
    filtered = _filter_support_rows(
        raw_rows,
        is_explicit_query=is_explicit_query,
        sector_set=_parse_filter_set(sectors),
    )
    curated = [_curate_support_area(r) for r in filtered]

    envelope: dict[str, Any] = {
        "data": curated,
        "metadata": {
            "records_count": count_rows(curated),
            "sectors_count": len({r["sector"] for r in curated}),
            "start_date": start_date,
            "end_date": end_date,
        },
    }
    if include_query:
        envelope["query"] = {
            "date": date,
            "start_date": start_date,
            "end_date": end_date,
            "sectors": sectors,
        }
    if warnings:
        envelope["warnings"] = warnings
    return envelope


@mcp.tool
def sector_flows_and_support(  # noqa: PLR0913
    view: Annotated[
        Literal["flows", "support_scores"],
        Field(description="Dollar flows and market share, or support scores and bias."),
    ],
    *,
    sectors: Annotated[
        str,
        Field(description="Comma-separated sector names; empty returns all."),
    ] = "",
    date: Annotated[
        str,
        Field(description="Single day (YYYY-MM-DD); omit when using a range."),
    ] = "",
    start_date: Annotated[
        str,
        Field(description="Range start (YYYY-MM-DD); defaults to a week ago."),
    ] = "",
    end_date: Annotated[
        str,
        Field(description="Range end (YYYY-MM-DD); defaults to today."),
    ] = "",
    include_query: Annotated[
        bool,
        Field(description="Include resolved query parameters."),
    ] = False,
    ctx: Context = _DEFAULT_CONTEXT,
) -> dict[str, Any]:
    """Compare institutional sector flows and support scores.

    Use flows for daily dollar volume and market share (default: past week).
    Use support_scores for supply/demand distributions of institutional levels
    below the latest close and support bias (default: latest available day).
    """
    validate_date_choice(date, start_date, end_date)
    client = resolve_client(ctx)
    resolved_start = date or start_date or one_week_ago_date_string()
    resolved_end = date or end_date or today_date_string()
    if view == "flows":
        return _sector_flows(
            client,
            resolved_start,
            resolved_end,
            sectors,
            include_query=include_query,
        )
    return _sector_support_scores(
        client,
        date,
        resolved_start,
        resolved_end,
        sectors,
        is_explicit_query=bool(date or start_date or end_date),
        include_query=include_query,
    )
