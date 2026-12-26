"""Infer candidate column roles using data and name evidence."""

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_datetime64_any_dtype, is_numeric_dtype

from app.schemas.semantic import Aggregation, Role, SemanticColumn

GEOGRAPHIC_NAMES = {
    "country", "continent", "region", "province", "city", "county", "district", "state",
    "municipality", "latitude", "longitude", "postcode", "postalcode", "zipcode",
}
TARGET_NAMES = {"target", "label", "outcome", "response", "churn", "default", "survived", "status", "yield"}
DIMENSION_NAMES = {"category", "class", "tier", "segment", "group", "type", "code", "level"}
SENSITIVE_PHRASES = {
    "email", "email address", "phone", "phone number", "mobile number", "telephone",
    "first name", "last name", "full name", "customer name", "patient name", "employee name",
    "address", "street address", "home address", "mailing address", "ip address", "date of birth", "dob",
    "birth date", "birthdate", "ssn", "social security number", "passport", "passport number",
    "aadhaar", "national id", "driver license", "bank account", "account number", "credit card",
    "card number", "patient id", "medical record", "diagnosis", "password", "api key",
}
BOOLEAN_TOKENS = {
    "yes": True, "no": False, "y": True, "n": False, "true": True, "false": False,
    "t": True, "f": False, "0": False, "1": True, "0.0": False, "1.0": True,
}
ISO_DATE_START = r"\d{4}-\d{2}-\d{2}(?:[T ].*)?"
EMAIL = r"[^\s@]+@[^\s@]+\.[^\s@]+"


@dataclass
class ColumnInspection:
    metadata: SemanticColumn
    values: pd.Series


def _name_words(name: str) -> list[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return re.findall(r"[a-z0-9]+", spaced.lower())


def _finite_numbers(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    return numeric.where(np.isfinite(numeric))


def _sample(values: pd.Series) -> pd.Series:
    return values if len(values) <= 256 else values.sample(256, random_state=42)


def _sensitivity(words: list[str], text_sample: pd.Series) -> str | None:
    padded = f" {' '.join(words)} "
    if any(f" {phrase} " in padded for phrase in SENSITIVE_PHRASES):
        return "The column name resembles personal, health, financial or credential data."
    if len(text_sample) and text_sample.str.fullmatch(EMAIL, na=False).any():
        return "A bounded sample contains email-shaped values."
    return None


def _temporal_kind(
    series: pd.Series, text_sample: pd.Series, words: set[str],
) -> tuple[str, str, pd.Series] | None:
    if is_datetime64_any_dtype(series.dtype):
        return "Timestamp", "Stored using a datetime data type.", series
    if words & {"year", "yyyy", "yr"} and len(text_sample):
        sample_numbers = _finite_numbers(text_sample)
        looks_like_year = sample_numbers.between(1800, 2200) & sample_numbers.mod(1).eq(0)
        if looks_like_year.fillna(False).mean() >= 0.9:
            numbers = _finite_numbers(series)
            years = numbers.where(numbers.between(1800, 2200) & numbers.mod(1).eq(0))
            return "Calendar year", "The name and sampled four-digit year values indicate a time dimension.", years
    if len(text_sample):
        iso = text_sample.str.fullmatch(ISO_DATE_START, na=False)
        parsed = pd.to_datetime(text_sample.where(iso), format="ISO8601", errors="coerce", utc=True)
        if parsed.notna().mean() >= 0.9 and parsed.notna().any():
            text = series.astype("string").str.strip()
            dates = pd.to_datetime(
                text.where(text.str.fullmatch(ISO_DATE_START, na=False)), format="ISO8601", errors="coerce", utc=True,
            )
            return "Date or timestamp", "At least 90% of the sampled non-missing values parse as ISO dates.", dates
    return None


def _measure_meaning(words: set[str]) -> str:
    if words & {"rainfall", "precipitation", "temperature", "humidity", "drought"}:
        return "Candidate environmental measurement"
    if words & {"yield", "harvest"}:
        return "Candidate agricultural outcome"
    if words & {"revenue", "price", "cost", "income", "spend", "profit"}:
        return "Candidate financial measurement"
    return "Candidate quantitative measure"


def _role(
    series: pd.Series, observed: pd.Series, sample: pd.Series, words: set[str], unique_count: int,
) -> tuple[Role, str, float, str, pd.Series]:
    if observed.empty:
        return "categorical_dimension", "Undetermined meaning", 0.2, "There are no observed values to interpret.", series
    native_numeric = is_numeric_dtype(series.dtype) and not is_bool_dtype(series.dtype)
    distinct_share = unique_count / len(observed)
    sampled_text = sample.astype("string").str.strip()
    unique_signal = bool(words & {"id", "identifier", "uuid", "guid", "key", "sku"})
    code_signal = "code" in words and not (words & GEOGRAPHIC_NAMES)
    if unique_signal or (code_signal and distinct_share >= 0.95 and unique_count > 1):
        return "identifier", "Candidate record or entity identifier", 0.9 if distinct_share >= 0.95 else 0.78, (
            "The name suggests an identifier. Repeated values may identify an entity across multiple rows."
        ), series
    temporal = _temporal_kind(series, sampled_text, words)
    if temporal is not None:
        meaning, reason, values = temporal
        return "date_time", meaning, 0.94, reason, values
    if words & GEOGRAPHIC_NAMES:
        return "geographic_dimension", "Candidate geographic location or coordinate", 0.86, (
            "The column name suggests a location. Geographic labels and coordinate conventions need confirmation."
        ), series
    boolean_sample = sampled_text.str.lower().map(BOOLEAN_TOKENS)
    flag_name = bool(words & {"flag", "status", "indicator", "is", "has", "drought", "churn"})
    has_word_tokens = sampled_text.str.fullmatch(r"[a-zA-Z]+", na=False).any()
    if is_bool_dtype(series.dtype) or (
        (flag_name or has_word_tokens) and boolean_sample.notna().all() and unique_count <= 8
    ):
        values = series if is_bool_dtype(series.dtype) else (
            series.astype("string").str.strip().str.lower().map(BOOLEAN_TOKENS).astype("boolean")
        )
        return "boolean", "Candidate true/false indicator", 0.97 if is_bool_dtype(series.dtype) else 0.87, (
            "The data type or sampled values support a true/false interpretation."
        ), values
    if words & DIMENSION_NAMES and unique_count <= 40 and (distinct_share <= 0.5 or unique_count <= 5):
        return "categorical_dimension", "Candidate category or coded grouping", 0.83, (
            "The name suggests labels or codes, and the values have limited cardinality."
        ), series
    numeric_sample = _finite_numbers(sampled_text)
    has_leading_zero_codes = sampled_text.str.fullmatch(r"0\d+", na=False).any()
    if native_numeric or (numeric_sample.notna().mean() >= 0.95 and not has_leading_zero_codes):
        return "numerical_measure", _measure_meaning(words), 0.93 if native_numeric else 0.77, (
            "Stored using a numeric data type." if native_numeric
            else "At least 95% of sampled values parse as numbers. Confirm numeric conversion before use."
        ), _finite_numbers(series)
    if not native_numeric and (sampled_text.str.len().median() >= 40 or (
        distinct_share >= 0.7 and sampled_text.str.count(r"\s+").median() >= 3
    )):
        return "free_text", "Candidate unstructured text", 0.83, (
            "The sampled values contain long strings or several words per entry."
        ), series
    confidence = 0.82 if distinct_share <= 0.5 else 0.56
    return "categorical_dimension", "Candidate label or grouping dimension", confidence, (
        "Repeated short labels support grouping." if distinct_share <= 0.5
        else "These values resemble labels, but high distinctness can also indicate identifiers or text."
    ), series


def inspect_column(series: pd.Series) -> ColumnInspection:
    name = str(series.name)
    name_words = _name_words(name)
    words = set(name_words)
    observed = series.dropna()
    sample = _sample(observed)
    unique_count = int(observed.nunique())
    role, meaning, confidence, reason, values = _role(series, observed, sample, words, unique_count)
    evidence = [reason, f"{len(observed)} non-missing values and {unique_count} distinct observed values."]
    roles = [role]
    sensitive = _sensitivity(name_words, sample.astype("string").str.strip())
    annotations = []
    if sensitive:
        roles.append("potentially_sensitive_data")
        evidence.append(sensitive)
        annotations.append("Review sensitivity before sharing or using this column in downstream analysis.")
    analytical_count = int(values.nunique(dropna=True))
    if words & TARGET_NAMES and role in {"boolean", "numerical_measure", "categorical_dimension"} and analytical_count > 1:
        roles.append("potential_target_variable")
        evidence.append("The name suggests an outcome or label. Confirm against the analysis objective.")
        annotations.append("Consider as an outcome only after confirming the definition and prediction objective.")

    aggregations: list[Aggregation] = []
    variance = None
    if not sensitive and len(observed):
        aggregations.append("count")
        if role in {"identifier", "categorical_dimension", "geographic_dimension", "boolean", "date_time"}:
            aggregations.append("count_distinct")
        if role in {"date_time", "numerical_measure"} and values.notna().any():
            aggregations.extend(["min", "max"])
        if role == "numerical_measure" and values.notna().any():
            aggregations.extend(["mean", "median"])
            if words & {"count", "quantity", "units", "revenue", "cost", "profit", "sales"} and not (
                words & {"rate", "ratio", "percent", "percentage", "average", "mean", "per", "pct"}
            ):
                aggregations.append("sum")
        if role == "boolean" and values.notna().any():
            aggregations.append("true_rate")
    if role == "numerical_measure" and not sensitive and values.notna().sum() >= 2:
        estimate = float(values.var())
        variance = estimate if np.isfinite(estimate) else None

    return ColumnInspection(
        SemanticColumn(
            column_name=name, data_type=str(series.dtype), semantic_meaning=meaning, role=role,
            roles=roles, confidence=confidence, evidence=evidence, nonmissing_count=len(observed),
            unique_count=unique_count, missing_percentage=round(100 * (1 - len(observed) / len(series)), 4) if len(series) else 0,
            possible_aggregations=aggregations, numeric_variance=variance, analytical_relevance="low",
            analytical_recommendations=annotations,
        ),
        values,
    )
