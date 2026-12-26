"""Find descriptive relationships and questions supported by a dataset."""

from collections.abc import Mapping
from itertools import combinations

import numpy as np
import pandas as pd

from app.schemas.semantic import Relationship, SemanticAnalysis, SuggestedQuestion
from app.services.semantic_columns import ColumnInspection, inspect_column

MAX_RELATIONSHIP_ROWS = 10_000
MAX_RELATIONSHIP_COLUMNS = 16
MAX_RELATIONSHIPS = 24


def _public(column: ColumnInspection) -> bool:
    return "potentially_sensitive_data" not in column.metadata.roles


def _groups(column: ColumnInspection) -> bool:
    unique = column.metadata.unique_count
    return (
        _public(column)
        and column.metadata.role in {"categorical_dimension", "geographic_dimension", "boolean"}
        and 2 <= unique <= 40
        and unique < column.metadata.nonmissing_count
    )


def _pearson(paired: pd.DataFrame) -> float | None:
    if len(paired) < 5 or paired.nunique().min() < 2:
        return None
    left, right = (paired.iloc[:, i].to_numpy(dtype=float, na_value=np.nan) for i in range(2))
    with np.errstate(invalid="ignore", over="ignore", divide="ignore"):
        coefficient = float(np.corrcoef(left, right)[0, 1])
    return coefficient if np.isfinite(coefficient) and abs(coefficient) >= 0.3 else None


def _cramers_v(paired: pd.DataFrame) -> float | None:
    if len(paired) < 12 or not paired.nunique().between(2, 20).all():
        return None
    table = pd.crosstab(paired.iloc[:, 0], paired.iloc[:, 1]).to_numpy()
    rows, columns = table.shape
    size = table.sum()
    expected = np.outer(table.sum(axis=1), table.sum(axis=0)) / size
    chi_squared = ((table - expected) ** 2 / expected).sum()
    phi_squared = max(0.0, chi_squared / size - (rows - 1) * (columns - 1) / (size - 1))
    adjusted_rows = rows - (rows - 1) ** 2 / (size - 1)
    adjusted_columns = columns - (columns - 1) ** 2 / (size - 1)
    denominator = min(adjusted_rows - 1, adjusted_columns - 1)
    if denominator <= 0:
        return None
    coefficient = min(1.0, float(np.sqrt(phi_squared / denominator)))
    return coefficient if coefficient >= 0.3 else None


def _relationships(
    measures: list[ColumnInspection], groups: list[ColumnInspection], sample_index: pd.Index,
) -> list[Relationship]:
    matches: list[Relationship] = []
    for method, candidates in (("pearson", measures), ("cramers_v", groups)):
        # Prefer columns with higher coverage when the candidate set exceeds the comparison budget.
        ordered = sorted(candidates, key=lambda col: col.metadata.missing_percentage)
        sampled = [
            (column.metadata.column_name, column.values.loc[sample_index])
            for column in ordered[:MAX_RELATIONSHIP_COLUMNS]
        ]
        for (left_name, left), (right_name, right) in combinations(sampled, 2):
            paired = pd.concat([left, right], axis=1).dropna()
            coefficient = _pearson(paired) if method == "pearson" else _cramers_v(paired)
            if coefficient is None:
                continue
            matches.append(Relationship(
                columns=(left_name, right_name), method=method, coefficient=round(coefficient, 4),
                paired_rows=len(paired), interpretation="Descriptive association. Causation cannot be inferred.",
            ))
    matches.sort(key=lambda item: abs(item.coefficient), reverse=True)
    return matches[:MAX_RELATIONSHIPS]


def _questions(
    measures: list[ColumnInspection], groups: list[ColumnInspection], times: list[ColumnInspection],
    indicators: list[ColumnInspection], relationships: list[Relationship], has_missing: bool,
    sample_index: pd.Index,
) -> list[SuggestedQuestion]:
    questions = []
    if has_missing:
        questions.append(SuggestedQuestion(
            question="Which columns have the highest percentage of missing values?", kind="data_quality", columns=[],
        ))
    for measure in measures[:2]:
        name = measure.metadata.column_name
        questions.append(SuggestedQuestion(
            question=f"What are the median and range of {name}?", kind="distribution",
            columns=[name], aggregation="median",
        ))
    for group in groups[:2]:
        group_name = group.metadata.column_name
        questions.append(SuggestedQuestion(
            question=f"How many records are in each {group_name} group?", kind="summary",
            columns=[group_name], aggregation="count",
        ))
        for measure in measures[:MAX_RELATIONSHIP_COLUMNS]:
            overlap = group.values.loc[sample_index].where(measure.values.loc[sample_index].notna())
            matched = measure.values.loc[sample_index].where(overlap.notna())
            if overlap.nunique() < 2 or matched.nunique() < 2:
                continue
            name = measure.metadata.column_name
            questions.append(SuggestedQuestion(
                question=f"Which {group_name} group has the highest average {name}?", kind="group_comparison",
                columns=[group_name, name], aggregation="mean",
            ))
            break
    for time in times[:2]:
        time_name = time.metadata.column_name
        for metric in [*indicators[:4], *measures[:MAX_RELATIONSHIP_COLUMNS]]:
            overlap = time.values.loc[sample_index].where(metric.values.loc[sample_index].notna())
            matched = metric.values.loc[sample_index].where(overlap.notna())
            if overlap.nunique() < 2 or matched.nunique() < 2:
                continue
            name = metric.metadata.column_name
            rate = metric.metadata.role == "boolean"
            quantity = f"the share of rows where {name} is true" if rate else f"average {name}"
            questions.append(SuggestedQuestion(
                question=f"How does {quantity} change over {time_name}?", kind="time_trend",
                columns=[time_name, name], aggregation="true_rate" if rate else "mean",
            ))
            break
        else:
            questions.append(SuggestedQuestion(
                question=f"How does the number of records change over {time_name}?", kind="time_trend",
                columns=[time_name], aggregation="count",
            ))
    for item in relationships[:2]:
        left, right = item.columns
        questions.append(SuggestedQuestion(
            question=f"How are {left} and {right} associated in the observed records?",
            kind="association", columns=[left, right],
        ))
    return questions


def analyze_semantics(frame: pd.DataFrame, descriptions: Mapping[str, str] | None = None) -> SemanticAnalysis:
    """Analyze local data. Optional provider descriptions are unverified annotations only."""
    frame = frame.reset_index(drop=True)
    inspected = [inspect_column(frame[name]) for name in frame.columns]
    public = [column for column in inspected if _public(column)]
    measures = [
        column for column in public
        if column.metadata.role == "numerical_measure" and column.values.nunique() >= 2
    ]
    indicators = [column for column in public if column.metadata.role == "boolean" and column.values.nunique() >= 2]
    groups = [column for column in public if _groups(column)]
    times = [column for column in public if column.metadata.role == "date_time" and column.values.nunique() >= 2]
    sample_index = (
        frame.sample(n=MAX_RELATIONSHIP_ROWS, random_state=42).index
        if len(frame) > MAX_RELATIONSHIP_ROWS else frame.index
    )
    relationships = _relationships(measures, groups, sample_index)
    measure_names = {column.metadata.column_name for column in measures}
    group_names = {column.metadata.column_name for column in groups}
    time_names = {column.metadata.column_name for column in times}
    useful = measure_names | group_names | time_names | {column.metadata.column_name for column in indicators}
    for column in inspected:
        metadata = column.metadata
        name = metadata.column_name
        metadata.relationships = [item for item in relationships if name in item.columns]
        if name in useful:
            # Use variance only within a column. Its magnitude is unit-dependent.
            varies = metadata.numeric_variance is None or metadata.numeric_variance > 0
            clear_role = metadata.confidence >= 0.8 or bool(metadata.relationships)
            metadata.analytical_relevance = "high" if metadata.missing_percentage <= 20 and clear_role and varies else "medium"
            if metadata.missing_percentage > 20:
                metadata.analytical_recommendations.append("Check coverage before comparing or aggregating this column.")
        if name in group_names:
            metadata.analytical_recommendations.append("Consider using this column to group observations.")
        if name in time_names:
            metadata.analytical_recommendations.append("Consider ordering or grouping observations by this time column.")
        if name in measure_names:
            metadata.analytical_recommendations.append("Consider summarizing this measure and inspecting its distribution.")
        if descriptions and _public(column):
            description = descriptions.get(name, "").strip()
            metadata.suggested_description = description[:500] or None

    return SemanticAnalysis(
        row_count=len(frame), column_count=len(inspected), columns=[item.metadata for item in inspected],
        relationships=relationships, relationship_sample_rows=len(sample_index),
        grouping_dimensions=[item.metadata.column_name for item in groups],
        aggregation_columns=[
            item.metadata.column_name for item in public
            if item.values.notna().any() and {"mean", "true_rate"}.intersection(item.metadata.possible_aggregations)
        ],
        time_series_columns=[item.metadata.column_name for item in times],
        potential_target_variables=[
            item.metadata.column_name for item in public if "potential_target_variable" in item.metadata.roles
        ],
        suggested_questions=_questions(measures, groups, times, indicators, relationships, bool(frame.isna().any().any()), sample_index),
        limitations=[
            "Meanings and confidence scores are heuristic candidates. Scores are not calibrated probabilities.",
            "Analytical relevance reflects descriptive usefulness. No predictive model or feature importance was evaluated.",
            "Associations use pairwise complete observations and cannot establish causation.",
            "Relationship screening uses up to 10,000 rows and 16 columns per method. Weak associations and insufficient pairs are omitted.",
            "Sensitivity flags are heuristic and cannot verify that a dataset is safe to share.",
        ],
    )
