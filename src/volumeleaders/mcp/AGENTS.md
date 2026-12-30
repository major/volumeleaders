# mcp/ - FastMCP Server Package

## OVERVIEW

MCP server modules that expose VolumeLeaders API data as LLM-callable tools using FastMCP.

## STRUCTURE

```text
mcp/
    __init__.py              # FastMCP server instance + lifespan
    utils.py                 # Shared helpers for all tools (client access, error handling, dates, dollars)
    tools/
        __init__.py          # Imports all tool modules to trigger registration
        dark_pool_profile.py
        institutional_outliers.py
        sector_factors.py
        sector_flows_and_support.py
        sector_rotation_rrg.py
        sector_themes.py
        trade_clusters.py
        trade_level_touches.py
        trade_levels.py
        trades.py
```

## MODULE ROLES

| Module | Purpose | Key Symbols |
|--------|---------|-------------|
| `__init__.py` | Server setup and lifecycle management | `VLContext`, `_lifespan()`, `mcp`, `main()` |
| `utils.py` | Shared utilities across tools | `resolve_client()`, `fetch_exhaustion_data()`, `capture_non_auth_error()`, `today_date_string()`, `one_week_ago_date_string()`, `ninety_days_ago_date_string()`, `one_year_ago_date_string()`, `count_rows()`, `format_date()`, `format_datekey_to_iso()`, `format_dollars()`, `curate_exhaustion()` |
| `tools/__init__.py` | Tool registration imports | Imports all tool modules as side effect |
| `tools/dark_pool_profile.py` | Dark pool volume profile scanner | `dark_pool_profile()` |
| `tools/institutional_outliers.py` | Statistical outlier trade volume scanner | `institutional_outliers()` |
| `tools/sector_factors.py` | Multi-factor sector momentum and risk scorecard | `sector_factors()` |
| `tools/sector_flows_and_support.py` | Sector dollar flows and supply/demand support scores | `sector_flows_and_support()` |
| `tools/sector_rotation_rrg.py` | JdK Relative Rotation Graph (RRG) modeler | `sector_rotation_rrg()` |
| `tools/sector_themes.py` | Hierarchical sector, theme, and ticker flow tree | `sector_themes()` |
| `tools/trade_clusters.py` | Trade cluster and cluster bomb scanner | `trade_clusters()`, private `_curate_cluster()` and `_curate_bomb()` |
| `tools/trade_level_touches.py` | Trade level touch scanner | `trade_level_touches()` and private curation/filter helpers |
| `tools/trade_levels.py` | Trade level lookup for a ticker | `trade_levels()` and private `_curate_level()` |
| `tools/trades.py` | Institutional block trade scanner | `trades()` and private `_curate_trade()`, `_resolve_dates()`, `_resolve_include_flags()`, `_format_time()`, `_collect_trade_types()` |

## CLIENT LIFECYCLE

- `VolumeLeadersClient` is **not** initialized at MCP lifespan startup. The lifespan yields an empty `VLContext` so transient cookie/auth failures do not crash the server.
- The shared client is created lazily on the first tool call that calls `resolve_client(ctx)` from `utils.py`. Subsequent calls reuse the cached client stored in `VLContext.client`.
- Lifespan shutdown calls `client.close()` only when the client was actually created.
- This pattern means tools see auth errors as per-tool errors instead of taking the entire server down on startup.

## RESPONSE CONTRACT

Tools return a dict envelope with stable keys:

- `query` (optional): normalized/resolved inputs, included when `include_query=True`. Useful for debugging resolved filter defaults.
- `data`: curated endpoint data (tool-specific structure)
- `summary` (optional): concise natural-language summary for LLM consumption. Included when it adds value beyond metadata.
- `warnings` (conditional): non-fatal endpoint errors. Omitted when empty to save tokens.
- `metadata`: response metadata such as truncation and selected limits

## TOOLS

- `sector_flows_and_support`: Requires `view="flows"` for daily institutional dollar volume and market share, or `view="support_scores"` for supply/demand distributions and support bias. Flows default to one week ago through today; support defaults to the latest available date in that window. An explicit date or range disables latest-date filtering. Supports `date`, `start_date`, `end_date`, `sectors`, and `include_query`. Market share uses all sectors as the denominator before applying the sector filter.

- `institutional_outliers`: Scanner for statistical block trade volume anomalies where dollar volume exceeds historical standard deviations (Z-score sigmas). date defaults to today, lookback_days defaults to 7, min_sigmas defaults to 2.0. Returns compact anomaly records (ticker, date, sector, industry, sigmas, dollars formatted, price, trades, trade_rank). Supports date, lookback_days, min_sigmas, tickers, sectors, max_results, and include_query parameters.

- `sector_themes`: Hierarchical institutional capital allocation inspector (Sector -> Subsector Theme -> Top Tickers). date defaults to today, top_themes defaults to 3, top_tickers defaults to 3. Returns a compact tree structure with dollar volumes, trade counts, and percentage shares. Supports date, sector, theme, top_themes, top_tickers, and include_query parameters.

- `sector_factors`: Multi-factor scorecard comparing sectors across momentum, relative strength, Sharpe ratio, beta, realized volatility, daily return, and percent advancers. Defaults to latest date and blended timeframe. Returns compact factor rows. Supports date, timeframe (blended, 10d, 20d, 40d), metric (all, momentum, relative_strength, sharpe, beta, realized_vol, daily_returns, advancers), sectors, and include_query parameters.

- `sector_rotation_rrg`: JdK Relative Rotation Graph (RRG) modeler categorizing sectors into 4 canonical quadrants (Leading, Weakening, Lagging, Improving) against SPY with trajectory headings and momentum velocity trails. window defaults to 20, roc_period defaults to 5, trail_length defaults to 3. Returns compact rotation records (sector, quadrant, rs_ratio, rs_momentum, trajectory, trail). Supports window, roc_period, trail_length, equity_only, sectors, and include_query parameters.

- `dark_pool_profile`: Dark pool price-volume distribution histogram and Point-of-Control (POC) analyzer for specified tickers. Identifies key accumulation nodes and positioning relative to latest close. tickers is required. start_date defaults to one week ago, end_date defaults to today, top_nodes_only defaults to True. Returns compact profile records (ticker, last_close, total_dp_dollars, price_range, poc_price_range, poc_dp_dollars, poc_relation, top_accumulation_nodes). Supports tickers (required), start_date, end_date, top_nodes_only, bins, and include_query parameters.

- `trade_clusters`: `kind="standard"` (default) returns `data.clusters` for one day (defaults to today). `kind="bombs"` returns `data.bombs` for exceptionally large events (defaults to one week ago through today). Both support `tickers`, `date`, and `max_results`; only bombs accept `start_date` and `end_date`. Both enrich rows using one snapshot lookup.

- `trade_level_touches`: Token-optimized scanner for trade level touch events via the TradeLevels DataTables endpoint. A trade level is a price where institutional block trades have accumulated; a touch is when price revisits that level intraday. Context-aware filter defaults: ticker queries get permissive filters (RelativeSize=0, TradeLevelRank=10, MinDollars=$500K), broad scans use tighter filters (RelativeSize=5, TradeLevelRank=5, MinDollars=$500M). Returns compact touch rows (ticker, time, price, dollars as formatted string like "$11.4B", volume, trades, rank, relative_size, level_origin_date, level_last_confirmed). No ticker metadata, no summary. Warnings omitted when empty. Supports date, tickers, relative_size, trade_level_rank, min_dollars, and max_results parameters.

- `trade_levels`: Lookup of institutional trade levels for a single ticker via the `GetChartTradeLevels` chart endpoint (same call vl-tv-bridge makes). Requires a ticker symbol. end_date defaults to today, start_date defaults to five years ago (matches the chart page lookback). Returns compact level rows (price, dollars formatted like "$166.5M", volume, trades, rank, relative_size, cumulative_distribution, level_origin_date, level_last_confirmed). No ticker in output (single-ticker tool, redundant). The chart endpoint does not accept min_dollars, relative_size, or trade_level_rank filters — only the level count. Supports ticker (required), start_date, end_date, and trade_level_count parameters.

- `trades`: Institutional block trade scanner with context-aware defaults. A block trade is a large-volume transaction by institutional investors. Context-aware date and filter defaults: ticker queries get 90-day lookback with phantom/offsetting included, broad scans default to today only with phantom/offsetting excluded. trade_rank defaults to 100 (ranked trades only). Returns compact trade rows (ticker, date, time, price, current_price from snapshots, dollars formatted, volume, trade_rank, dollars_multiplier, cumulative_distribution, trade_count, types as list like ["dark_pool", "sweep"] or ["block"] for standard trades, sector, last_comparable_date). Sortable by time (default, newest first), rank (best first), dollars (biggest first), or multiplier (most unusual first). Supports pagination via offset + max_results. Supports tickers, start_date, end_date, trade_rank, min_dollars, min_volume, sort_by, offset, and max_results parameters.

## CONVENTIONS

- Register tools with `@mcp.tool` from `volumeleaders.mcp`.
- Each tool lives in its own file under `tools/`.
- Related modes use a flat `Literal` selector and private handlers. Reject conflicting single dates and date ranges before resolving the client.
- Shared helpers go in `utils.py`, tool-specific helpers stay private in the tool file.
- Keep tool return values as plain dict/list primitives (not full Pydantic model dumps).
- Curate high-signal fields from large endpoint models.
- Include a `summary` string when it adds value beyond metadata. Omit for token-optimized tools.
- Include `warnings` only when non-empty. Omit the key entirely for clean responses.

## ADDING A NEW TOOL

1. Create a new file in `tools/` (e.g., `tools/my_tool.py`).
2. Import `mcp` from `volumeleaders.mcp` and decorate the tool function with `@mcp.tool`.
3. Access the client via `resolve_client(ctx)` from `utils.py`.
4. Return the standard envelope shape (`query`/`data`/`warnings`/`metadata`, optionally `summary`).
5. Add the import to `tools/__init__.py`.
6. Add unit tests in `tests/test_mcp/`.
7. Update this file and parent AGENTS docs if conventions or module roles change.
