# Dataset API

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
