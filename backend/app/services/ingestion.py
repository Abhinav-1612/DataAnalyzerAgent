"""CSV and XLSX readers that normalize source columns deterministically."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
from charset_normalizer import from_bytes
from openpyxl import load_workbook
from pandas.api.types import is_object_dtype

from app.config import settings
SUPPORTED_EXTENSIONS = {".csv", ".xlsx"}


class DatasetIngestionError(ValueError):
    """Raised when an uploaded file cannot be ingested as a tabular dataset."""


def _detect_encoding(sample_bytes: bytes) -> str:
    if sample_bytes.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return "utf_32"
    if sample_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf_16"
    if sample_bytes.startswith(b"\xef\xbb\xbf"):
        return "utf_8_sig"
    try:
        sample_bytes.decode("utf_8", errors="strict")
        return "utf_8"
    except UnicodeDecodeError:
        # Windows-1252 is the most common legacy CSV encoding for Western European exports.
        try:
            sample_bytes.decode("cp1252", errors="strict")
            return "cp1252"
        except UnicodeDecodeError:
            detected = from_bytes(sample_bytes).best()
            return detected.encoding if detected and detected.encoding else "latin_1"


def _normalized_columns(original_names: list[object]) -> tuple[list[str], list[str]]:
    originals = ["" if name is None else str(name) for name in original_names]
    if any(len(name) > 240 for name in originals):
        raise DatasetIngestionError("Column names must contain at most 240 characters.")
    normalized: list[str] = []
    used: set[str] = set()
    for index, original in enumerate(originals, start=1):
        base = original.strip() or f"column_{index}"
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}__{suffix}"
            suffix += 1
        used.add(candidate)
        normalized.append(candidate)
    return originals, normalized


def _csv_dialect(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
    except csv.Error:
        first_line = sample.splitlines()[0] if sample.splitlines() else ""
        return max((",", "\t", ";", "|"), key=first_line.count)


def _validate_csv_rows(path: Path, encoding: str, delimiter: str, expected_columns: int) -> None:
    """Stream-check CSV record widths before Pandas' permissive index inference."""
    try:
        with path.open("r", encoding=encoding, errors="replace", newline="") as source:
            reader = csv.reader(source, delimiter=delimiter, strict=True)
            next(reader, None)
            records = 0
            for line_number, row in enumerate(reader, start=2):
                if not row:
                    continue
                records += 1
                _check_shape(records, expected_columns)
                if row and len(row) != expected_columns:
                    raise DatasetIngestionError(
                        f"Malformed CSV row near line {line_number}: expected {expected_columns} fields, got {len(row)}."
                    )
                if any("\x00" in cell for cell in row):
                    raise DatasetIngestionError("CSV fields cannot contain null characters.")
    except csv.Error as error:
        raise DatasetIngestionError("Malformed CSV structure or a field exceeds the parser limit.") from error


def _check_shape(rows: int, columns: int) -> None:
    if rows > settings.max_ingest_rows or columns > settings.max_ingest_columns or rows * columns > settings.max_ingest_cells:
        raise DatasetIngestionError("The dataset exceeds the configured row, column, or cell limit.")


def _read_csv(path: Path) -> tuple[pd.DataFrame, list[str], list[str]]:
    with path.open("rb") as source:
        sample_bytes = source.read(128 * 1024)
    if not sample_bytes:
        raise DatasetIngestionError("The uploaded CSV file is empty.")

    encoding = _detect_encoding(sample_bytes)
    try:
        sample = sample_bytes.decode(encoding, errors="replace")
        delimiter = _csv_dialect(sample)
        header_reader = csv.reader(io.StringIO(sample), delimiter=delimiter)
        original_values = next(header_reader, None)
        if original_values is None:
            raise DatasetIngestionError("The CSV file does not contain a header row.")
        _check_shape(0, len(original_values))
        if any("\x00" in header for header in original_values):
            raise DatasetIngestionError("CSV headers cannot contain null characters.")
        original_names, normalized_names = _normalized_columns(original_values)
        _validate_csv_rows(path, encoding, delimiter, len(original_names))
        dataframe = pd.read_csv(
            path,
            sep=delimiter,
            encoding=encoding,
            encoding_errors="replace",
            header=0,
            low_memory=False,
            on_bad_lines="error",
        )
    except DatasetIngestionError:
        raise
    except Exception as error:
        raise DatasetIngestionError("Unable to parse the CSV file.") from error

    if len(original_names) != dataframe.shape[1]:
        raise DatasetIngestionError("The CSV header does not match the number of data columns.")
    dataframe.columns = normalized_names
    return dataframe, original_names, normalized_names


def _read_xlsx(path: Path) -> tuple[pd.DataFrame, list[str], list[str]]:
    try:
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > 2000 or sum(entry.file_size for entry in entries) > settings.max_xlsx_expanded_mb * 1024**2:
                raise DatasetIngestionError("The XLSX archive exceeds the configured expansion limit.")
        workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
        try:
            if not workbook.worksheets:
                raise DatasetIngestionError("The XLSX file does not contain a worksheet.")
            worksheet = workbook.worksheets[0]
            worksheet.reset_dimensions()
            records = []
            columns = 0
            for row in worksheet.iter_rows(values_only=True):
                columns = max(columns, len(row))
                _check_shape(len(records), columns)
                records.append(row)
        finally:
            workbook.close()
        while records and not any(value is not None for value in records[-1]):
            records.pop()
        if not records or not columns:
            raise DatasetIngestionError("The XLSX file is empty.")
        header = list(records[0]) + [None] * (columns - len(records[0]))
        original_names, normalized_names = _normalized_columns(header)
        dataframe = pd.DataFrame((list(row) + [None] * (columns - len(row)) for row in records[1:]), columns=normalized_names)
        return dataframe, original_names, normalized_names
    except DatasetIngestionError:
        raise
    except Exception as error:
        raise DatasetIngestionError("Unable to parse the XLSX file.") from error


def load_dataset(path: str | Path, extension: str) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Load a supported upload once and return data plus source/normalized headers."""
    source_path = Path(path)
    if extension.lower() == ".csv":
        result = _read_csv(source_path)
    elif extension.lower() == ".xlsx":
        result = _read_xlsx(source_path)
    else:
        raise DatasetIngestionError("Only CSV and XLSX files are supported.")

    dataframe, original_names, normalized_names = result
    if dataframe.empty or dataframe.shape[1] == 0:
        raise DatasetIngestionError("The uploaded dataset has a header but no data rows.")

    return dataframe, original_names, normalized_names

def parquet_compatible(dataframe: pd.DataFrame) -> pd.DataFrame:
    """Return a normalized copy with mixed object columns represented consistently."""
    normalized = dataframe
    for column in dataframe.columns:
        if not is_object_dtype(dataframe[column].dtype):
            continue
        type_count = dataframe[column].dropna().map(lambda value: type(value).__name__).nunique()
        if type_count > 1:
            if normalized is dataframe:
                normalized = dataframe.copy()
            normalized[column] = normalized[column].map(lambda value: value if pd.isna(value) else str(value))
    return normalized
