import pandas as pd
import pytest

from app.schemas.cleaning import CleaningPlan
from app.services.cleaning import CleaningError, execute_cleaning, recommend_cleaning


def run(frame, action, **parameters):
    plan = CleaningPlan(operations=[{"action": action, **parameters}])
    return execute_cleaning(frame, plan)


@pytest.mark.parametrize(("action", "options", "expected"), [
    ("mean_imputation", {}, [1.0, 11 / 3, 2.0, 8.0]),
    ("median_imputation", {}, [1.0, 2.0, 2.0, 8.0]),
    ("constant_imputation", {"value": 9}, [1.0, 9.0, 2.0, 8.0]),
    ("interpolate", {"order_by": "order"}, [1.0, 1.25, 2.0, 8.0]),
    ("forward_fill", {"order_by": "order"}, [1.0, 1.0, 2.0, 8.0]),
    ("backward_fill", {"order_by": "order"}, [1.0, 2.0, 2.0, 8.0]),
])
def test_numeric_fills(action, options, expected):
    frame = pd.DataFrame({"order": [0, 1, 4, 5], "value": [1, None, 2, 8]})
    result = run(frame, action, column="value", **options)
    assert result.frame["value"].tolist() == pytest.approx(expected)
    assert frame["value"].isna().sum() == 1
    assert result.comparison["before"]["missing_cells"] == 1
    assert result.comparison["after"]["missing_cells"] == 0
    assert result.operations[0]["before"] == [{"row_index": 1, "values": {"value": None}}]
    assert result.operations[0]["after"][0]["values"]["value"] == pytest.approx(expected[1])


@pytest.mark.parametrize(("action", "label"), [
    ("mode_imputation", "a"), ("unknown_category", "Unknown"), ("missing_category", "Missing"),
])
def test_categorical_imputation(action, label):
    result = run(pd.DataFrame({"value": ["a", "b", None, "a"]}), action, column="value")
    assert result.frame["value"].tolist() == ["a", "b", label, "a"]


@pytest.mark.parametrize(("columns", "expected"), [(None, [1, 2, 3]), (["key"], [1, 3])])
def test_duplicate_detection_and_removal(columns, expected):
    frame = pd.DataFrame({"key": ["a", "a", "a", "b"], "value": [1, 1, 2, 3]})
    inspected = run(frame, "inspect_duplicates", columns=columns)
    assert inspected.frame.equals(frame)
    assert inspected.operations[0]["matched_records"] == len(frame) - len(expected)
    assert inspected.operations[0]["before"][0]["row_index"] == 1
    cleaned = run(frame, "remove_duplicates", columns=columns)
    assert cleaned.frame["value"].tolist() == expected


@pytest.mark.parametrize(("method", "threshold", "upper"), [("iqr", 1.5, 0.0), ("zscore", 1.0, 60.0)])
@pytest.mark.parametrize("treatment", ["retain", "remove", "clip", "winsorize"])
def test_outlier_methods_and_treatments(method, threshold, upper, treatment):
    frame = pd.DataFrame({"value": [0, 0, 0, 0, 100]})
    result = run(frame, "handle_outliers", column="value", method=method, threshold=threshold, treatment=treatment)
    log = result.operations[0]
    assert log["matched_records"] == 1
    assert log["outliers"]["upper_bound"] == upper
    assert log["before"][0]["values"] == {"value": 100}
    expected = {"retain": [0, 0, 0, 0, 100], "remove": [0, 0, 0, 0],
                "clip": [0, 0, 0, 0, upper], "winsorize": [0, 0, 0, 0, upper]}
    assert result.frame["value"].tolist() == expected[treatment]


@pytest.mark.parametrize(("action", "values", "expected", "options"), [
    ("convert_numeric", ["10", "2.5", "invalid", "inf"], [10.0, 2.5, None, None], {}),
    ("convert_boolean", [" YES ", "False", "0", "maybe"], [True, False, False, None], {}),
    ("trim_whitespace", [" A ", "B", None], ["A", "B", None], {}),
    ("normalize_categories", [" A ", "a", "A", None], ["A", "A", "A", None], {}),
    ("parse_dates", ["2024-02-29", "2024-02-30", "02/03/2024", None],
     ["2024-02-29T00:00:00+00:00", None, None, None], {}),
    ("parse_dates", ["31/01/2024", None], ["2024-01-31T00:00:00+00:00", None], {"date_format": "%d/%m/%Y"}),
])
def test_type_and_text_corrections(action, values, expected, options):
    from app.services.profiling import json_value

    result = run(pd.DataFrame({"value": values}), action, column="value", **options)
    assert [json_value(value) for value in result.frame["value"]] == expected


def test_date_fill_and_ordered_interpolation_boundaries():
    frame = pd.DataFrame({"order": [4, 0, 1, 2, 3], "value": [None, None, 1, None, 3]})
    result = run(frame, "interpolate", column="value", order_by="order")
    assert result.frame["value"].isna().tolist() == [True, True, False, False, False]
    assert result.frame["value"].iloc[3] == 2.0
    dates = run(pd.DataFrame({"value": ["2024-01-01", None]}), "parse_dates", column="value").frame
    filled = run(dates, "constant_imputation", column="value", value="2024-02-01")
    assert filled.frame["value"].iloc[1] == pd.Timestamp("2024-02-01", tz="UTC")
    with pytest.raises(CleaningError, match="unique"):
        run(frame.assign(order=1), "forward_fill", column="value", order_by="order")


def test_interpolation_uses_date_spacing_and_preserves_row_order():
    frame = pd.DataFrame({
        "order": pd.to_datetime(["2024-01-05", "2024-01-01", "2024-01-02"], utc=True),
        "value": [8, 0, None],
    })
    result = run(frame, "interpolate", column="value", order_by="order")
    assert result.frame["value"].tolist() == [8.0, 0.0, 2.0]
    assert result.frame["order"].equals(frame["order"])


def test_recommendations_reflect_data_characteristics():
    frame = pd.DataFrame({
        "skewed": [1, 1, 2, 4, 100, None],
        "symmetric": [-2, -1, 0, 1, 2, None],
        "dates": ["2024-01-01", "2024-02-30", None, None, None, None],
        "numbers": ["1", "2", "3", "4", "oops", None],
        "labels": [" North", "north", "South", None, "North", "South"],
    })
    report = recommend_cleaning(frame)
    actions = {(item["column"], item["recommended_action"]) for item in report["recommendations"]}
    assert {("skewed", "median_imputation"), ("symmetric", "mean_imputation"),
            ("dates", "parse_dates"), ("numbers", "convert_numeric"),
            ("labels", "trim_whitespace"), ("labels", "normalize_categories")} <= actions
    assert report["columns"][2]["invalid_date_count"] == 1
    assert report["columns"][2]["invalid_date_preview"][0]["row_index"] == 1
    assert report["columns"][3]["invalid_numeric_count"] == 1
    assert report["missing_rows"]["count"] == 4
    assert sum(item["missing_count"] for item in report["missing_by_data_type"].values()) == 8
    assert all(item["requires_approval"] for item in report["recommendations"])
