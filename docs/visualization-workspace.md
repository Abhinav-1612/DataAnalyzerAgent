# Visualization workspace

## Implementation audit

The original dataset overview rendered completeness, column types and missingness from the saved profile. Analytical chat separately executed a typed plan with Pandas and DuckDB, generated a Plotly specification, checked it against the execution result and sent it to a shared React renderer. It supported bars, lines, areas, distributions, boxes, scatter plots, pies, donuts, heatmaps and cohort comparisons. The overview lacked a schema-adaptive analytical gallery. Chart editing, per-chart filters and reusable versioned chart configurations were missing.

## How a chart is produced

1. Upload persists the original file, normalized Parquet and profile. A background task obtains semantic metadata and ranks candidate plans. The first two candidates appear on the dataset overview.
2. The planner weighs coverage, semantic roles, cardinality and relationships, then penalizes repeated sections and measures. Sparse or unsuitable datasets can have fewer suggestions.
3. The existing execution and verification functions calculate each chart and compare results. The same Plotly encoder and figure checks serve both chat and the gallery. Configure the query timeout, maximum analysis rows and projection memory with `WORKFLOW_QUERY_TIMEOUT_SECONDS`, `WORKFLOW_MAX_ANALYSIS_ROWS` and `GALLERY_PROJECTION_MB`.
4. Snapshots are cached under the dataset storage directory by version, plan and renderer revision. Each bookmark references its immutable snapshot. Dataset ownership is checked before listing, rendering, saving or reopening.
5. The gallery supports full-width and grid views, section selection, expansion, editing, filters, CSV export, Plotly PNG export and JSON export of actual plotted channels. The raw file remains unchanged.

## Reading charts

Scatter and multivariate plots report their displayed sample. Correlation statistics use all eligible pairs. Percent-stacked views require complete nonnegative additive results. Unordered categories use comparison charts. Trends show observed periods and do not impute missing periods. Choropleth boundaries for custom regions and joins across separate datasets are outside the current workflow. Coordinate maps use Plotly geographic assets, which may require network access on first render. Large uploads remain subject to the configured ingestion and projection limits.
