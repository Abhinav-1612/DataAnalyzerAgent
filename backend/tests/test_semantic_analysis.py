import pandas as pd
import pytest

from app.services.semantic_analysis import analyze_semantics


def test_infers_roles_outcomes_and_questions_from_unfamiliar_climate_data():
    count = 16
    frame = pd.DataFrame({
        "StationID": [f"S{i:02}" for i in range(count)],
        "Country": ["Chile"] * 8 + ["Peru"] * 8,
        "Year": [2018, 2019, 2020, 2021] * 4,
        "Rainfall_mm": list(range(16, 32)),
        "Crop_Yield": [value * 2 for value in range(16, 32)],
        "Drought_Status": ["Yes", "No"] * 8,
        "ClimateZone": ["Dry"] * 8 + ["Coastal"] * 8,
        "Note": [f"Long field note with observations from station {i} and local conditions." for i in range(count)],
        "Contact": [f"user{i}@example.test" for i in range(count)],
        "Always_the_same": [100] * count,
        "Sensor_Aux": [None] * 15 + [5.0],
        "sample_date": pd.date_range("2020-01-01", periods=count, tz="UTC"),
    })
    result = analyze_semantics(frame, descriptions={"Rainfall_mm": "Possible rainfall depth", "Contact": "Private"})
    by_name = {column.column_name: column for column in result.columns}
    assert by_name["StationID"].role == "identifier"
    assert by_name["Country"].role == "geographic_dimension"
    assert by_name["Year"].role == by_name["sample_date"].role == "date_time"
    assert by_name["Rainfall_mm"].role == "numerical_measure"
    assert "environmental" in by_name["Rainfall_mm"].semantic_meaning
    assert "potential_target_variable" in by_name["Crop_Yield"].roles
    assert by_name["Drought_Status"].role == "boolean"
    assert by_name["Note"].role == "free_text"
    assert "potentially_sensitive_data" in by_name["Contact"].roles
    assert by_name["Contact"].suggested_description is None
    assert by_name["Rainfall_mm"].suggested_description == "Possible rainfall depth"
    assert by_name["Always_the_same"].analytical_relevance == "low"
    assert by_name["Sensor_Aux"].analytical_relevance == "low"
    assert {"Country", "ClimateZone"} <= set(result.grouping_dimensions)
    assert set(result.time_series_columns) == {"Year", "sample_date"}
    assert {"Drought_Status", "Crop_Yield"} <= set(result.potential_target_variables)
    pearson = next(match for match in result.relationships if match.method == "pearson")
    assert set(pearson.columns) == {"Rainfall_mm", "Crop_Yield"}
    assert pearson.coefficient == 1
    assert pearson.paired_rows == count
    categorical = next(match for match in result.relationships if match.method == "cramers_v")
    assert set(categorical.columns) == {"Country", "ClimateZone"}
    assert categorical.coefficient == pytest.approx(1)
    assert len(by_name["Country"].relationships) > 0
    assert {"group_comparison", "time_trend", "association", "data_quality"} <= {
        item.kind for item in result.suggested_questions
    }
    assert all(set(item.columns) <= set(frame.columns) - {"Contact"} for item in result.suggested_questions)
    assert "user0@example.test" not in result.model_dump_json()


def test_checks_clean_numeric_text_and_dates_without_inventing_associations():
    frame = pd.DataFrame({
        "AmountText": ["1.4", "2.0", "8.1", None],
        "Recorded": ["2024-01-01", "2024-02-01", None, "2024-04-01"],
        "WarehouseCode": ["008", "009", "010", "011"],
        "Password": ["x", "x", "y", "z"],
        "Missing": [None] * 4,
    })
    result = analyze_semantics(frame)
    columns = {item.column_name: item for item in result.columns}
    assert columns["AmountText"].role == "numerical_measure"
    assert columns["AmountText"].confidence < 0.8
    assert columns["Recorded"].role == "date_time"
    assert columns["WarehouseCode"].role == "identifier"
    assert columns["Password"].possible_aggregations == []
    assert columns["Missing"].confidence == 0.2
    assert not result.relationships
    assert any(item.columns == ["Recorded", "AmountText"] for item in result.suggested_questions)


def test_suggestions_require_joint_support_and_handle_empty_datasets():
    frame = pd.DataFrame({
        "Category": ["A", "A", "B", "B", None, None, None, None],
        "Year": [2020, 2021, 2020, 2021, None, None, None, None],
        "Reading": [None, None, None, None, 1, 2, 3, 4],
    })
    result = analyze_semantics(frame)
    assert not any(item.kind == "group_comparison" for item in result.suggested_questions)
    assert not any(item.kind == "time_trend" and "Reading" in item.columns for item in result.suggested_questions)
    assert not analyze_semantics(frame.iloc[:0]).suggested_questions


def test_pairwise_complete_observations_keep_direction_and_count():
    frame = pd.DataFrame({
        "LevelA": [1, 2, 3, 4, 5, None, 7],
        "TotalB": [14, 12, 10, 8, 6, 4, None],
    })
    result = analyze_semantics(frame)
    relationship = result.relationships[0]
    assert relationship.method == "pearson"
    assert relationship.coefficient == -1
    assert relationship.paired_rows == 5
