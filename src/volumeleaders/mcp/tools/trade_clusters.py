"""MCP tool for institutional trade clusters and cluster bombs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastmcp.dependencies import CurrentContext
from fastmcp.exceptions import ToolError
from pydantic import Field

from volumeleaders._exceptions import APIError
from volumeleaders.endpoints.trades import get_trade_cluster_bombs, get_trade_clusters
from volumeleaders.mcp import mcp
from volumeleaders.mcp.utils import (
    capture_non_auth_error,
    count_rows,
    fetch_snapshot_prices,
    format_date,
    format_dollars,
    one_week_ago_date_string,
    resolve_client,
    today_date_string,
    validate_date_choice,
)

_DECIMAL_PLACES = 2
_DEFAULT_CONTEXT = CurrentContext()

if TYPE_CHECKING:
    from fastmcp import Context

    from volumeleaders._client import VolumeLeadersClient
    from volumeleaders.models import TradeCluster, TradeClusterBomb


def _format_time_range(cluster: TradeCluster | TradeClusterBomb) -> str:
    """Format the cluster's 24-hour time window as HH:MM - HH:MM."""
    start = cluster.min_full_time_string24[:5]
    end = cluster.max_full_time_string24[:5]
    return f"{start} - {end}"


def _curate_cluster(
    cluster: TradeCluster,
    snapshots: dict[str, float],
) -> dict[str, Any]:
    """Return compact trade cluster fields for MCP consumption.

    Field definitions:
      ticker: Symbol of the stock/ETF.
      sector: Market sector of the security.
      industry: Market industry of the security.
      time_range: Window of clustered trades ("HH:MM - HH:MM").
      trade_count: Number of institutional block trades in this cluster.
      current_price: Live price from snapshot data. None when
        snapshot lookup fails.
      cluster_price: Price at which the cluster formed.
      dollars: Formatted total dollar volume of the cluster ("$5.8M",
        "$2.2B"). Reflects accumulated institutional block trade value.
      volume: Total share volume in the cluster.
      rank: Significance rank (1 = largest by dollar volume,
        9999 = unranked).
      dollars_multiplier: This cluster's dollar volume relative to
        typical institutional activity. Higher = more unusual.
      cumulative_distribution: Cumulative percentile of institutional
        dollar volume (0.0-1.0). Values near 1.0 mean this cluster
        is among the largest seen.
      last_comparable_date: When a similar-sized cluster last occurred
        for this ticker. None if no prior comparable cluster exists.
    """
    return {
        "ticker": cluster.ticker,
        "sector": cluster.sector,
        "industry": cluster.industry,
        "time_range": _format_time_range(cluster),
        "trade_count": cluster.trade_count,
        "current_price": snapshots.get(cluster.ticker),
        "cluster_price": cluster.price,
        "dollars": format_dollars(cluster.dollars),
        "volume": cluster.volume,
        "rank": cluster.trade_cluster_rank,
        "dollars_multiplier": round(cluster.dollars_multiplier, _DECIMAL_PLACES),
        "cumulative_distribution": cluster.cumulative_distribution,
        "last_comparable_date": format_date(cluster.last_comparible_trade_cluster_date),
    }


def _curate_bomb(
    bomb: TradeClusterBomb,
    snapshots: dict[str, float],
) -> dict[str, Any]:
    """Curate a ranked bomb with its trading date and current snapshot price."""
    return {
        "ticker": bomb.ticker,
        "date": format_date(bomb.date),
        "time_range": _format_time_range(bomb),
        "trade_count": bomb.trade_count,
        "sector": bomb.sector,
        "industry": bomb.industry,
        "current_price": snapshots.get(bomb.ticker),
        "dollars": format_dollars(bomb.dollars),
        "volume": bomb.volume,
        "rank": bomb.trade_cluster_bomb_rank,
        "dollars_multiplier": round(bomb.dollars_multiplier, _DECIMAL_PLACES),
        "cumulative_distribution": bomb.cumulative_distribution,
        "last_comparable_date": format_date(
            bomb.last_comparable_trade_cluster_bomb_date,
        ),
    }


def _fetch_standard_clusters(
    client: VolumeLeadersClient,
    tickers: str,
    query_date: str,
    max_results: int,
) -> dict[str, Any]:
    """Fetch, enrich, and curate a single day's standard clusters."""
    warnings: list[str] = []
    clusters_data: list[dict[str, Any]] | None = None
    total_count: int | None = None
    try:
        raw_clusters = get_trade_clusters(
            client,
            tickers=tickers,
            start_date=query_date,
            end_date=query_date,
            length=max_results,
        )
        snapshots = fetch_snapshot_prices(client, warnings=warnings)
        clusters_data = [_curate_cluster(c, snapshots) for c in raw_clusters]
        total_count = raw_clusters[0].total_rows if raw_clusters else 0
    except (APIError, LookupError, RuntimeError, TypeError, ValueError) as error:
        capture_non_auth_error(warnings, "Failed to fetch trade clusters", error)

    result: dict[str, Any] = {}
    result["data"] = {"clusters": clusters_data}
    if warnings:
        result["warnings"] = warnings
    result["metadata"] = {
        "cluster_count": count_rows(clusters_data),
        "total_available": total_count,
    }
    return result


def _fetch_cluster_bombs(
    client: VolumeLeadersClient,
    tickers: str,
    start_date: str,
    end_date: str,
    max_results: int,
) -> dict[str, Any]:
    """Fetch, enrich, and curate exceptionally large cluster events."""
    warnings: list[str] = []
    bombs_data: list[dict[str, Any]] | None = None
    total_count: int | None = None
    try:
        raw_bombs = get_trade_cluster_bombs(
            client,
            tickers=tickers,
            start_date=start_date,
            end_date=end_date,
            length=max_results,
        )
        snapshots = fetch_snapshot_prices(client, warnings=warnings)
        bombs_data = [_curate_bomb(b, snapshots) for b in raw_bombs]
        total_count = raw_bombs[0].total_rows if raw_bombs else 0
    except (APIError, LookupError, RuntimeError, TypeError, ValueError) as error:
        capture_non_auth_error(warnings, "Failed to fetch trade cluster bombs", error)

    result: dict[str, Any] = {
        "data": {"bombs": bombs_data},
        "metadata": {
            "bomb_count": count_rows(bombs_data),
            "total_available": total_count,
        },
    }
    if warnings:
        result["warnings"] = warnings
    return result


@mcp.tool
def trade_clusters(  # noqa: PLR0913
    tickers: Annotated[
        str,
        Field(description="Comma-separated symbols; empty scans all."),
    ] = "",
    date: Annotated[
        str,
        Field(description="Single trading day (YYYY-MM-DD); no range."),
    ] = "",
    max_results: Annotated[
        int,
        Field(ge=1, le=500, description="Maximum rows to return."),
    ] = 50,
    ctx: Context = _DEFAULT_CONTEXT,
    *,
    kind: Annotated[
        Literal["standard", "bombs"],
        Field(description="Regular clusters or exceptionally large cluster bombs."),
    ] = "standard",
    start_date: Annotated[
        str,
        Field(description="Bombs only: YYYY-MM-DD; defaults to a week ago."),
    ] = "",
    end_date: Annotated[
        str,
        Field(description="Bombs only: YYYY-MM-DD; defaults to today."),
    ] = "",
) -> dict[str, Any]:
    """Find institutional trade clusters or cluster bombs.

    Standard clusters group block trades in the same ticker and time window
    on one day (default: today). Bombs are exceptionally large clusters
    (default: past week through today). Rank 1 is largest; 9999 is unranked
    for standard clusters. The dollars multiplier indicates unusual size.
    """
    if kind == "standard":
        if start_date or end_date:
            msg = "Range parameters are only for bombs; use date for standard clusters."
            raise ToolError(msg)
        return _fetch_standard_clusters(
            resolve_client(ctx),
            tickers,
            date or today_date_string(),
            max_results,
        )

    validate_date_choice(date, start_date, end_date)
    return _fetch_cluster_bombs(
        resolve_client(ctx),
        tickers,
        date or start_date or one_week_ago_date_string(),
        date or end_date or today_date_string(),
        max_results,
    )
