# Dataset API

## Authentication

The liveness and readiness endpoints are public. Dataset, workflow, analytics, and AI routes require an account. Send `Authorization: Bearer <access_token>` with the examples below. To get a token, send `POST /api/auth/register?transport=bearer` or `POST /api/auth/login?transport=bearer` with a JSON email address and password. Registration requires a password of 12–128 characters and may be disabled by the operator.

Browser sign-in omits `transport` and receives an HttpOnly session cookie. Cookie-authenticated writes require the allowed browser origin. `GET /api/auth/me` returns the current account and `POST /api/auth/logout` revokes that session. Dataset lookups return `404` for resources owned by another account.

`GET /api/datasets` accepts `offset` and a `limit` up to 500. `GET /api/analytics/history` accepts optional `dataset_id`, `conversation_id`, and a `limit` up to 50. `GET /api/datasets/{id}/workflows/{workflow_id}/activity` returns task status without the full analytical response. The shared provider usage endpoint is disabled by default and can be enabled with `EXPOSE_SHARED_PROVIDER_USAGE` in a trusted environment.

All dataset endpoints are under `/api/datasets`. Uploads use multipart field `file`. CSV and XLSX files are accepted, with a default maximum upload size of 50 MiB (`MAX_UPLOAD_SIZE_MB`). The source file is stored byte-for-byte in `backend/storage/datasets/<dataset-id>/original/`; a normalized Parquet copy and a cached deterministic profile are stored with it.

## Endpoints

| Method | Path | Result |
| --- | --- | --- |
| `POST` | `/api/datasets/upload` | Create a dataset and return metadata plus its full profile (`201`). |
| `GET` | `/api/datasets` | List metadata for uploaded datasets (`200`). |
| `GET` | `/api/datasets/{dataset_id}` | Get one dataset's metadata (`200`, `404` if unknown). |
| `GET` | `/api/datasets/{dataset_id}/preview?offset=0&limit=100` | Read a bounded preview (`limit` is 1–1000). |
| `GET` | `/api/datasets/{dataset_id}/profile` | Return the profile computed at upload time. |
| `DELETE` | `/api/datasets/{dataset_id}` | Delete the metadata and stored dataset files (`204`). |

Malformed/empty files return `422`, unsupported extensions return `400`, and over-limit uploads return `413`. Missing dataset IDs return `404`. Every error uses FastAPI's `{"detail":"..."}` response format.

## Upload example

```bash
curl -X POST http://localhost:8000/api/datasets/upload \
  -F "file=@sales.csv;type=text/csv"
```

Sample response produced from `tests/fixtures/sales_demo.csv` (the timestamp and dataset ID are generated for each upload):

```json
{
  "dataset_id": "2a52d5ba-2519-4a6a-9c64-3d2c6c57fca6",
  "name": "sales",
  "original_filename": "sales.csv",
  "uploaded_at": "2026-12-09T10:00:00+00:00",
  "row_count": 3,
  "column_count": 2,
  "file_size_bytes": 42,
  "processing_status": "ready",
  "current_version": 1,
  "original_column_names": ["region", "revenue"],
  "normalized_column_names": ["region", "revenue"],
  "profile": {
    "row_count": 3,
    "column_count": 2,
    "memory_usage_bytes": 193,
    "duplicate_row_count": 0,
    "missing_value_count": 0,
    "missing_value_percentage": 0.0,
    "data_completeness_percentage": 100.0,
    "columns": [
      {
        "column_name": "region",
        "original_column_name": "region",
        "data_type": "str",
        "missing_count": 0,
        "missing_percentage": 0.0,
        "unique_count": 3,
        "cardinality": "low",
        "sample_values": ["West", "East", "North"],
        "mean": null,
        "median": null,
        "standard_deviation": null,
        "minimum": null,
        "maximum": null,
        "skewness": null,
        "category_frequencies": [
          {"value": "West", "count": 1},
          {"value": "East", "count": 1},
          {"value": "North", "count": 1}
        ],
        "potential_outliers": {
          "count": 0,
          "percentage": 0.0,
          "lower_bound": null,
          "upper_bound": null
        }
      },
      {
        "column_name": "revenue",
        "original_column_name": "revenue",
        "data_type": "int64",
        "missing_count": 0,
        "missing_percentage": 0.0,
        "unique_count": 3,
        "cardinality": "low",
        "sample_values": [120, 80, 150],
        "mean": 116.6666666667,
        "median": 120.0,
        "standard_deviation": 35.1188458428,
        "minimum": 80,
        "maximum": 150,
        "skewness": -0.4232731603,
        "category_frequencies": [],
        "potential_outliers": {
          "count": 0,
          "percentage": 0.0,
          "lower_bound": 47.5,
          "upper_bound": 187.5
        }
      }
    ]
  }
}
```

## List and detail examples

`GET /api/datasets` returns a JSON array of metadata objects (the upload response's fields excluding `profile`). `GET /api/datasets/{dataset_id}` returns one such metadata object.

```json
[
  {
    "dataset_id": "2a52d5ba-2519-4a6a-9c64-3d2c6c57fca6",
    "name": "sales",
    "original_filename": "sales.csv",
    "uploaded_at": "2026-12-09T10:00:00+00:00",
    "row_count": 3,
    "column_count": 2,
    "file_size_bytes": 42,
    "processing_status": "ready",
    "current_version": 1,
    "original_column_names": ["region", "revenue"],
    "normalized_column_names": ["region", "revenue"]
  }
]
```

## Preview example

`GET /api/datasets/{dataset_id}/preview?offset=0&limit=2`:

```json
{
  "dataset_id": "2a52d5ba-2519-4a6a-9c64-3d2c6c57fca6",
  "columns": ["region", "revenue"],
  "offset": 0,
  "limit": 2,
  "returned_rows": 2,
  "total_rows": 3,
  "data": [
    {"region": "West", "revenue": 120},
    {"region": "East", "revenue": 80}
  ]
}
```

## Profile example

`GET /api/datasets/{dataset_id}/profile` returns the cached profile object from the upload response:

```json
{
  "dataset_id": "2a52d5ba-2519-4a6a-9c64-3d2c6c57fca6",
  "profile": {
    "row_count": 3,
    "column_count": 2,
    "memory_usage_bytes": 193,
    "duplicate_row_count": 0,
    "missing_value_count": 0,
    "missing_value_percentage": 0.0,
    "data_completeness_percentage": 100.0,
    "columns": [
      {
        "column_name": "region",
        "original_column_name": "region",
        "data_type": "str",
        "missing_count": 0,
        "missing_percentage": 0.0,
        "unique_count": 3,
        "cardinality": "low",
        "sample_values": ["West", "East", "North"],
        "mean": null,
        "median": null,
        "standard_deviation": null,
        "minimum": null,
        "maximum": null,
        "skewness": null,
        "category_frequencies": [
          {"value": "West", "count": 1},
          {"value": "East", "count": 1},
          {"value": "North", "count": 1}
        ],
        "potential_outliers": {"count": 0, "percentage": 0.0, "lower_bound": null, "upper_bound": null}
      },
      {
        "column_name": "revenue",
        "original_column_name": "revenue",
        "data_type": "int64",
        "missing_count": 0,
        "missing_percentage": 0.0,
        "unique_count": 3,
        "cardinality": "low",
        "sample_values": [120, 80, 150],
        "mean": 116.6666666667,
        "median": 120.0,
        "standard_deviation": 35.1188458428,
        "minimum": 80,
        "maximum": 150,
        "skewness": -0.4232731603,
        "category_frequencies": [],
        "potential_outliers": {"count": 0, "percentage": 0.0, "lower_bound": 47.5, "upper_bound": 187.5}
      }
    ]
  }
}
```

Category frequencies are limited to the 20 most common values; samples are limited to five values, including for high-cardinality columns.

## Delete example

`DELETE /api/datasets/{dataset_id}` returns an empty `204 No Content` response. A subsequent detail request returns:

```json
{"detail":"Dataset not found."}
```

## Dataset cleaning

All four routes use `/api/datasets/{dataset_id}/cleaning`.

| Method and suffix | Result |
| --- | --- |
| `GET /recommendations` | Current version, structured recommendations, exact duplicate previews, missing cells by column, row and data type, and default IQR and Z-score reports. Use `?limit=5` to change sample sizes. |
| `POST /preview` | Run the selected operations in memory and return before and after summaries, affected sample rows, and a preview token tied to the operation list and current version. |
| `POST /apply` | Save the approved result as a new version and return its version number, parent version, and transformation log (`201`). |
| `GET /history` | Return the original version and subsequent cleaning and restore entries in order. |

Upload `tests/fixtures/sample.csv`, then pass selected recommendation operations or build a plan. For example, post this JSON to `/preview`:

```json
{
  "operations": [
    {"action": "remove_duplicates", "columns": ["country", "rainfall", "rainfall__2"]},
    {"action": "missing_category", "column": "category"}
  ],
  "sample_limit": 5
}
```

The sample starts with four rows and one missing cell. After the plan it has three rows and zero missing cells. To save it, send the same operations to `/apply` with `"approved": true` and `"preview_token"` set to the value returned by the preview. The API returns `409` for missing approval, a token that no longer matches the plan and version, or a plan with no changes. Invalid operations and column names return `422`.

| Operation | Parameters and behavior |
| --- | --- |
| `inspect_duplicates`, `remove_duplicates` | Optional `columns` selects a duplicate key. Preview shows later matches, and removal preserves the first occurrence in current row order. |
| `mean_imputation`, `median_imputation` | Set `column`. Fill nulls using finite numeric observations. |
| `constant_imputation` | Set `column` and a compatible `value`. Date constants use ISO format. |
| `interpolate`, `forward_fill`, `backward_fill` | Set `column` and `order_by` to a numeric or datetime column with unique, complete values. Interpolation fills internal numeric gaps using the distance between ordering values. |
| `mode_imputation`, `unknown_category`, `missing_category` | Set `column`. Category labels are `Unknown` and `Missing`. |
| `handle_outliers` | Set numeric `column`, optionally `method` (`iqr` or `zscore`), positive `threshold`, and `treatment` (`retain`, `remove`, `clip`, or `winsorize`). Defaults are IQR × 1.5 or absolute population Z-score > 3. Clipping and winsorizing cap values at the selected method's bounds. |
| `convert_numeric`, `convert_boolean`, `parse_dates` | Set `column`. Invalid entries become null and are counted in the preview. Dates default to ISO with UTC normalization. Set `date_format` to an explicit format for other date strings. |
| `trim_whitespace`, `normalize_categories` | Set `column`. Category normalization merges labels that differ only by whitespace or case, choosing the most frequent trimmed spelling and breaking ties by first appearance. |
| `revert_original` | Submit as the only operation. Preview and approve it to save the initial normalized data as a new current version. |

Cleaned Parquet files are stored under the dataset's `versions/` directory. Subsequent dataset preview and profile requests use the current version. Row indices in cleaning previews are zero-based positions from the version being reviewed and stay consistent across operations in the same plan.

## Semantic dataset intelligence

Upload a dataset, copy its ID, and use one of these routes. Each response identifies the dataset version it describes.

| Method and path | Result |
| --- | --- |
| `GET /api/datasets/{dataset_id}/semantic-profile` | Returns column interpretations and evidence, supported aggregation candidates, analytical relevance, relationships, and suggested questions. Computes and saves the profile on first access to a version. |
| `GET /api/datasets/{dataset_id}/suggested-questions` | Returns the questions from the same versioned profile, including the columns and main aggregation for each question when applicable. |
| `POST /api/datasets/{dataset_id}/semantic-profile/refresh` | Recomputes the profile for the current dataset version without changing the data. Send an empty request body. |

For example, a dataset with a recurring `Country` column and numeric `Rainfall_mm` measurements can produce this suggested question:

```json
{
  "question": "Which Country group has the highest average Rainfall_mm?",
  "kind": "group_comparison",
  "columns": ["Country", "Rainfall_mm"],
  "aggregation": "mean"
}
```

- `role` is the primary interpretation. `roles` also contains secondary flags such as `potential_target_variable` and `potentially_sensitive_data`. Confidence is a heuristic score from 0 to 1. Use the accompanying evidence to confirm the interpretation.
- Analytical relevance describes usefulness for summarizing, grouping, or comparing observed data. The service performs no predictive evaluation. An outcome flag reflects a possible analytical role.
- Pearson correlation uses at least five pairwise complete observations. Bias-corrected Cramér's V uses at least 12 and considers category pairs with at most 20 observed levels per column. Each relationship includes its paired row count. Screening considers up to 10,000 rows and 16 columns per method, and reports coefficients with absolute value at least 0.3. Associations alone cannot establish causation.
- Questions use available columns and observed overlaps. Numeric and date strings can receive candidate roles based on safe parsing. Clean or confirm these columns before relying on their interpretation.
- Sensitivity detection uses column names and bounded samples. Flagged columns are excluded from relationship screening and column-specific question suggestions. The profile omits raw sample values, and the semantic service makes no external calls.

The next request after cleaning or restoring a dataset analyzes its new version. Unknown IDs or missing artifacts return `404`. If the current version changes during recomputation, the request returns `409` and can be retried.

## Visualization gallery and decision questions

Dataset workspaces also expose a deterministic chart gallery. An upload schedules preparation after the response. The overview requests the two highest-ranked views, and the Visualizations tab lists the full selection. Changing a configuration recomputes only that chart. Opportunities are ranked by semantic role, usable observations, cardinality, missingness, relationships, profile outliers and overlap with other selected views.

| Method and route under `/api/datasets/{id}` | Result |
| --- | --- |
| GET `/visualizations` | Current version, available fields, ranked candidate plans |
| POST `/visualizations/{version}/render` | Validated analytical plan to verified figure, results, assumptions and version |
| POST `/visualizations/{version}/save` | Bookmark a verified snapshot with display settings |
| GET `/visualizations/saved` | Bookmarks owned through this dataset |
| GET `/visualizations/saved/{bookmark_id}` | Reopen the saved version, including after cleaning |

The cache lives alongside dataset artifacts. PNG export uses the Plotly toolbar. CSV export contains the analytical result rows. Point views indicate usable and displayed observation counts. Density, violin and ECDF views use deterministic sampling of at most 512 finite values per group. Coordinate maps require latitude and longitude in degrees. Funnels require explicitly numbered stages. The background warmup runs in the API process and interrupted renders can be requested again.

When a question asks for a decision about named groups, the app can return a descriptive comparison. It filters to the named groups and, when a single relevant categorical outcome can be identified, reports the outcome count and percentage within each group. Missing outcome values have their own category. A stacked percentage bar chart shows the same verified shares. Eligibility, individual need, and recommended actions require decision criteria and supporting evidence.

## Calculated measures in dataset chat

Chat also supports a weighted mean and a ratio of totals. For example, ask `Weighted average of Price weighted by Units by Region` or `Ratio of totals of Revenue to Units where Region equals East`. The numerator and denominator use the same finite pairs. Zero denominators yield an undefined value, and negative weights require clarification. Explicit formulas can run without a provider call. More complex wording can use the configured Groq planner with a compact schema for the operands, grouping, filters, rank and limit. DuckDB computes the result and the critic compares it to an independent Pandas calculation.

Dataset chat supports up to eight ordered arithmetic steps per query. A step can add, subtract, multiply or divide numerical columns, earlier steps, and finite decimal constants. The executor calculates each value per row. DuckDB checks the calculated column against the operands before the critic releases the answer. Missing inputs, zero denominators, and non-finite results produce missing values.

For example, ask `Create a new column Efficiency = Distance / Fuel`, then `What is the average Efficiency?` in the same conversation. Or ask `Total of Quantity times (Unit Price minus Discount) by Region` and select a bar chart. Each example uses column names from its own dataset. Calculated columns belong to the analysis and its follow-up context. The uploaded file and cleaned dataset versions retain their stored schema. A row preview returns at most the plan's row limit, while aggregates process the matching dataset rows within the configured resource limits.

## Optional Groq integration

Set `GROQ_API_KEY` in the backend's local `.env` file and restart the backend. `GROQ_MODEL` defaults to `openai/gpt-oss-120b` and `GROQ_FALLBACK_MODEL` to `openai/gpt-oss-20b`. Both models support [Groq strict structured outputs](https://console.groq.com/docs/structured-outputs). Select other models only if they support strict JSON schema on your Groq account.

| Method and path | Result |
| --- | --- |
| `GET /api/llm/health` | Reports whether Groq is configured and checks visibility of both configured models using Groq's model listing. |
| `GET /api/llm/usage` | Returns per-process generation attempts, successful responses, error counts, token usage, and the latest rate-limit headers by task and model. Counts reset on restart. |
| `POST /api/datasets/{dataset_id}/semantic-profile/interpret` | Adds a separate set of candidate descriptions for up to eight public columns. |
| `POST /api/datasets/{dataset_id}/cleaning/ai-recommendations` | Prioritizes up to five items from the deterministic cleaning recommendations. Approval and execution still use the cleaning API. |

The POST routes accept an empty body. They return the dataset version, validated advice, provider and model information, token counts, and a `cached` flag. Successful results are reused for 15 minutes per dataset version and process. Cached responses include the original call's token counts, while usage totals count provider attempts only. A dataset with no eligible columns or recommendations returns an empty list without a completion call. Prompts for these routes contain bounded column metadata or issue summaries. They contain no data rows or raw sample values.

The request budget uses `GROQ_MAX_PROMPT_CHARS`, `GROQ_HISTORY_TURNS`, and `GROQ_MAX_OUTPUT_TOKENS`. `GROQ_TEMPERATURE` and `GROQ_TIMEOUT_SECONDS` apply to each model attempt. `GROQ_MAX_RETRIES` and `GROQ_MAX_RETRY_DELAY_SECONDS` limit retries per model. Short rate limits honor `Retry-After` when present. Daily quota exhaustion and delays exceeding the configured cap end the request promptly. Limits come from [Groq account settings and response headers](https://console.groq.com/docs/rate-limits).

With `GROQ_FALLBACK_ENABLED=true`, the provider tries the configured alternate at most once per request after the primary model is unavailable or exhausts its timeout or transient error retry budget. Query planning can also use the alternate when the primary returns an invalid structured plan. Rate limits and invalid credentials stop model switching. AI routes return a safe error code and message when no result is available. Dataset, preview, profiling, cleaning, and deterministic semantic routes work with an empty key.

### Live smoke test

With a Groq key configured, open FastAPI's local `/docs` page. Call `GET /api/llm/health`, upload `tests/fixtures/sales_demo.csv` through `POST /api/datasets/upload`, and use its ID in `POST /api/datasets/{dataset_id}/semantic-profile/interpret`. A successful response contains the model name and structured descriptions. This consumes a completion on your account. The automated backend suite uses mocked Groq transport and makes no authenticated Groq calls.

## LangGraph workflows

Upload a dataset first. The workflow endpoints use the returned dataset ID.

| Method and path | Result |
| --- | --- |
| `POST /api/datasets/{dataset_id}/workflows` | Start a `profile`, `semantic`, `prepare`, or `analyze` workflow. Returns its ID, current state, and agent trace. |
| `GET /api/datasets/{dataset_id}/workflows/{workflow_id}` | Read the saved workflow, including any pending request and the current results. |
| `POST /api/datasets/{dataset_id}/workflows/{workflow_id}/resume` | Resume the current interrupt with a human decision. A stale interrupt ID returns `409`. |

### Prepare and approve cleaning

Use `backend/tests/fixtures/sample.csv` to try the two review steps. Start with:

```json
{"task":"prepare","use_ai":false}
```

The returned status is `requires_selection` if the dataset has cleaning recommendations. Send the returned `pending.interrupt_id` to the resume route with your selected plan:

```json
{
  "action":"select",
  "interrupt_id":"<selection interrupt ID>",
  "cleaning_plan":{"operations":[{"action":"remove_duplicates"}]}
}
```

The graph returns `requires_approval` with a new interrupt ID and a before and after comparison. Inspect the preview and send `{"action":"approve","interrupt_id":"<approval interrupt ID>"}` to save a new dataset version. Send `reject` with the same ID to continue with the current version. You can also use `skip` at selection or supply a `cleaning_plan` to the initial request to move directly to preview. Row samples are available through the separate cleaning preview API.

The checkpoint file is stored in the dataset's directory, so a paused workflow can resume after a server restart. If the dataset version changes before approval, the workflow reports a conflict and preserves the newer version. A cleaning receipt is saved in the same database transaction as the transformation. This prevents the graph from reapplying cleaning when execution stops after the database commit. Use `{"action":"continue"}` to resume an unfinished checkpoint that is waiting on work rather than a human decision.

### Analyze a question

With Groq configured, start a workflow with a question such as `{"task":"analyze","question":"Which country has the highest average rainfall?"}`. A subsequent question can pass the returned `conversation_id`. The planner sees recent questions and compact plan summaries from that dataset version. You can also supply an explicit plan to run locally without Groq:

```json
{
  "task":"analyze",
  "use_ai":false,
  "analysis_plan":{
    "intent":"aggregate",
    "aggregation":"mean",
    "measure":"rainfall",
    "group_by":["country"],
    "filters":[{"column":"rainfall","operator":"gte","value":"2"}],
    "order":"descending",
    "limit":10,
    "clarification":""
  }
}
```

On the sample CSV, the filter leaves two rows. The verified averages are 1000 for C and 2 for B. The chart uses the same values. The analyst supports allowlisted aggregation, sorting, grouping and typed filters, up to 100 result rows. `true_rate` is a proportion from 0 to 1 over observed boolean values. Set `visualize:false` to skip the chart, or `explain:true` to ask Groq to select highlights from facts after Pandas verifies them. Analytical execution reads only the projected columns and applies `WORKFLOW_MAX_ANALYSIS_ROWS` and `WORKFLOW_QUERY_TIMEOUT_SECONDS`.

The trace records actual agent actions, timestamps, retry counts, sanitized errors, and summary counts. A failed Critic check withholds the result and chart. `needs_clarification` returns a follow-up question and conversation ID. A missing key produces an explicit workflow error for natural-language planning, while deterministic preparation, profiling, and explicit plans remain available.

## Natural-language analytics

Upload a dataset and use the returned ID. For a fully local walkthrough, upload `backend/tests/fixtures/analytics_climate.csv`.

| Method and path | Purpose |
| --- | --- |
| `POST /api/datasets/{dataset_id}/analytics` | Ask a question. Returns the verified answer or a clarification. Set `background: true` for an immediate `202` and execution ID. |
| `GET /api/datasets/{dataset_id}/analytics/{execution_id}` | Retrieve the current status or finished payload. |
| `POST /api/datasets/{dataset_id}/analytics/{execution_id}/resume` | Requeue an unfinished background job after contention or a worker restart. |

Send this JSON to the start endpoint:

```json
{"question":"Which country has the highest drought rate?","use_ai":false}
```

The example returns **Aster at 75%**. Three of its four observed status values are positive. Each response includes `answer`, `metric_definition`, `results`, `chart_data`, `insights`, `assumptions`, `limitations`, `execution_id`, and the plan when available. A result row for the example is:

```json
{"groups":["Aster"],"value":75.0,"observations":4,"numerator":3,"denominator":4}
```

Use the returned `conversation_id` with “Show the top 10” to keep the previous metric and change its limit. Then ask “Now compare their rainfall” with that same ID. The last question is filtered to the groups actually returned by the previous verified result. Unfinished, failed, or older dataset versions do not establish a new selection.

Common English questions run locally. With Groq configured, other wording can produce a strict JSON plan. The planner receives column metadata and a short conversation summary. DuckDB executes the allowed operation using bound filter values, and Pandas verifies the values before the graph releases the result. Outputs describe the denominator, calendar boundaries, and unsupported or ambiguous requests.

| Analysis | Example or interpretation |
| --- | --- |
| Aggregations and rankings | “Show the top 10 countries by average rainfall.” Grouped results support counts, distinct counts, means, medians, sums, minima, maxima, and percentages. |
| Filters | “What is average rainfall where country equals Aster?” Use `and` for several conditions. |
| Time series and split periods | “What is the yearly drought rate trend?” For “before and after 2020,” the split year is excluded. Ask “before and since 2020” to include it in the later period. |
| Correlation | “Is rainfall correlated with crop yield?” Pearson correlation uses rows with both measures observed. It does not establish causation. |
| Distribution and outliers | “Show the distribution of crop yield in 4 bins” or “Find rainfall outliers using z-score threshold 2.” Outlier indices are zero-based positions in the analyzed version. |
| Missingness | “Which columns have the highest missing-value percentage?” The denominator is all rows within the analysis scope. |

A percentage requires a valid binary indicator or an explicit positive category, such as “What percentage of Region is East?” The denominator includes only rows with an observed indicator or category after filtering. A severity index alone cannot define an event rate. The engine asks for clarification when the event, time field, or requested scope is unclear.

Queries are bounded to 100 returned rows or groups, 30 histogram bins, five filters, and three grouping dimensions. The executor projects relevant columns and reuses the projection for verification in the same run. Background jobs persist their inputs and execution IDs. After a restart, requeue an unfinished job with the resume endpoint. The single local worker setup does not require a separate queue service.

### Plotly figures and validation

Use the optional request field `visualization` to choose a chart. Values include `auto`, `bar`, `horizontal_bar`, `line`, `area`, `pie`, `donut`, `scatter`, `histogram`, `box`, `heatmap`, `correlation_heatmap`, `table`, and `none`. You can also request a chart in the question. The response's `chart` contains `kind`, `data`, `layout`, and `config`. Pass `data`, `layout`, and `config` directly to Plotly.js. `chart_data` still contains the same traces for existing clients.

- Pie and donut charts require a complete, nonnegative additive result across two to eight groups. An unsuitable request falls back to a comparison chart and explains why.
- Histograms render precomputed bin counts. Distribution comparisons use the same edges for each group. Box plots use computed quartiles and observed extrema for whiskers.
- Scatter plots show a bounded set of actual paired observations. Correlation heatmaps support two to eight measures, give the paired count per cell, and leave undefined correlations blank.
- Time charts use calendar order and separate series for additional groups. The trend description uses the first and last returned periods.

Try `{"question":"Compare distributions of crop yield across countries","visualization":"box","use_ai":false}` against the climate fixture. To request inference, ask “Is the correlation of rainfall and crop yield significant?” or “Run a Welch t-test for rainfall by region.” The results state the test assumptions. Associations and group comparisons do not establish causation.

`validation` reports whether columns, grouping, calculations, filters, missing values, denominators, chart data, and the explanation passed their checks. Incorrect calculations stop the workflow immediately. The graph can return to visualization or explanation once to repair a presentation error. A failed recheck withholds results and charts. With `review_interpretation:true` and Groq configured, the model can select highlights from verified facts after the deterministic checks pass.
