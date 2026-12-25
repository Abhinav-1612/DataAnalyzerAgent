from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models import Dataset
from app.api.datasets import get_storage_root, get_upload_limit

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    database_engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(database_engine)
    test_session = sessionmaker(bind=database_engine, autoflush=False, autocommit=False)
    storage_root = tmp_path / "storage"

    def override_db():
        session = test_session()
        try:
            yield session
        finally:
            session.close()

    monkeypatch.setattr("app.main.initialize_database", lambda: None)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage_root] = lambda: storage_root
    app.dependency_overrides[get_upload_limit] = lambda: 50 * 1024 * 1024
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    database_engine.dispose()


def test_csv_upload_retrieval_profile_preview_and_delete(client: TestClient, tmp_path: Path) -> None:
    source_bytes = (FIXTURES / "sample.csv").read_bytes()
    response = client.post(
        "/api/datasets/upload",
        files={"file": ("../../sales;data.csv", source_bytes, "text/csv")},
    )
    assert response.status_code == 201, response.text
    uploaded = response.json()
    dataset_id = uploaded["dataset_id"]
    assert uploaded["original_filename"] == "sales;data.csv"
    assert uploaded["row_count"] == 4
    assert uploaded["column_count"] == 5
    assert uploaded["processing_status"] == "ready"
    assert uploaded["current_version"] == 1
    assert uploaded["original_column_names"] == ["country", "rainfall", "rainfall", "category", "mixed"]
    assert uploaded["normalized_column_names"] == ["country", "rainfall", "rainfall__2", "category", "mixed"]
    assert uploaded["profile"]["duplicate_row_count"] == 1
    assert uploaded["profile"]["missing_value_count"] == 1
    assert uploaded["profile"]["data_completeness_percentage"] == 95.0
    category_profile = next(item for item in uploaded["profile"]["columns"] if item["column_name"] == "category")
    assert category_profile["category_frequencies"][0] == {"value": "dry", "count": 2}
    rainfall_profile = uploaded["profile"]["columns"][1]
    assert rainfall_profile["mean"] == 251.0
    assert rainfall_profile["potential_outliers"]["count"] == 1

    listed = client.get("/api/datasets")
    assert listed.status_code == 200
    assert [item["dataset_id"] for item in listed.json()] == [dataset_id]
    detail = client.get(f"/api/datasets/{dataset_id}")
    assert detail.status_code == 200
    assert detail.json()["row_count"] == 4

    profile = client.get(f"/api/datasets/{dataset_id}/profile")
    assert profile.status_code == 200
    assert profile.json()["profile"] == uploaded["profile"]
    preview = client.get(f"/api/datasets/{dataset_id}/preview?offset=1&limit=2")
    assert preview.status_code == 200
    assert preview.json()["returned_rows"] == 2
    assert preview.json()["data"][0]["country"] == "A"

    database_engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    with sessionmaker(bind=database_engine)() as session:
        row = session.query(Dataset).filter_by(dataset_id=dataset_id).one()
        original_path = tmp_path / "storage" / row.original_file_reference
        normalized_path = tmp_path / "storage" / row.storage_path
        dataset_directory = original_path.parents[1]
        assert original_path.read_bytes() == source_bytes
        assert normalized_path.is_file()
        assert row.file_size_bytes == len(source_bytes)

    deletion = client.delete(f"/api/datasets/{dataset_id}")
    assert deletion.status_code == 204
    assert client.get(f"/api/datasets/{dataset_id}").status_code == 404
    assert not dataset_directory.exists()
    assert client.get("/api/datasets").json() == []
    database_engine.dispose()


def test_xlsx_upload_and_preview(client: TestClient, tmp_path: Path) -> None:
    xlsx_bytes = (FIXTURES / "sample.xlsx").read_bytes()
    response = client.post(
        "/api/datasets/upload",
        files={"file": ("example.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert response.status_code == 201, response.text
    uploaded = response.json()
    assert uploaded["row_count"] == 3
    assert uploaded["original_column_names"] == ["city", "score", "score", "group", "mixed"]
    assert uploaded["normalized_column_names"][2] == "score__2"
    mixed_profile = next(item for item in uploaded["profile"]["columns"] if item["column_name"] == "mixed")
    assert mixed_profile["numeric_value_count"] == 2
    assert mixed_profile["mean"] == 1.0
    preview = client.get(f"/api/datasets/{uploaded['dataset_id']}/preview")
    assert preview.status_code == 200
    assert preview.json()["data"][0]["city"] == "Oslo"


@pytest.mark.parametrize(
    ("filename", "content", "expected_status"),
    [
        ("empty.csv", b"", 422),
        ("header-only.csv", b"name,value\n", 422),
        ("bad.txt", b"name,value\nA,1\n", 400),
        ("malformed.csv", b"name,value\nA,1,extra\n", 422),
        ("broken.xlsx", b"not an xlsx workbook", 422),
    ],
)
def test_invalid_or_empty_uploads(
    client: TestClient,
    filename: str,
    content: bytes,
    expected_status: int,
) -> None:
    response = client.post("/api/datasets/upload", files={"file": (filename, content)})
    assert response.status_code == expected_status, response.text
    assert client.get("/api/datasets").json() == []


def test_large_file_rejected_before_parsing(client: TestClient) -> None:
    app.dependency_overrides[get_upload_limit] = lambda: 16
    response = client.post("/api/datasets/upload", files={"file": ("large.csv", b"a,b\n" + b"x" * 32)})
    assert response.status_code == 413
    assert client.get("/api/datasets").json() == []


def test_each_upload_gets_a_distinct_dataset_id(client: TestClient) -> None:
    content = (FIXTURES / "sample.csv").read_bytes()
    first = client.post("/api/datasets/upload", files={"file": ("same.csv", content)})
    second = client.post("/api/datasets/upload", files={"file": ("same.csv", content)})
    assert first.status_code == second.status_code == 201
    assert first.json()["dataset_id"] != second.json()["dataset_id"]


def test_csv_encoding_and_delimiter_detection(client: TestClient) -> None:
    content = "city;note\nMünchen;crème brûlée\n".encode("cp1252")
    response = client.post("/api/datasets/upload", files={"file": ("europe.csv", content)})
    assert response.status_code == 201, response.text
    dataset_id = response.json()["dataset_id"]
    preview = client.get(f"/api/datasets/{dataset_id}/preview").json()
    assert preview["data"][0] == {"city": "München", "note": "crème brûlée"}


def test_profile_caps_high_cardinality_frequency_lists() -> None:
    from app.services.profiling import profile_dataset

    profile = profile_dataset(pd.DataFrame({"identifier": [f"id-{i}" for i in range(100)]}))
    column = profile["columns"][0]
    assert column["unique_count"] == 100
    assert column["cardinality"] == "high"
    assert len(column["category_frequencies"]) <= 20
    assert len(column["sample_values"]) <= 5


def test_cleaning_workflow_through_api(client: TestClient, tmp_path: Path) -> None:
    original = (FIXTURES / "sample.csv").read_bytes()
    upload = client.post("/api/datasets/upload", files={"file": ("sample.csv", original)})
    assert upload.status_code == 201
    dataset_id = upload.json()["dataset_id"]
    dataset_url = f"/api/datasets/{dataset_id}"
    cleaning_url = f"{dataset_url}/cleaning"
    source_dir = tmp_path / "storage" / "datasets" / dataset_id
    source = source_dir / "original" / "sample.csv"
    initial_parquet = (source_dir / "normalized.parquet").read_bytes()

    recommendations = client.get(f"{cleaning_url}/recommendations")
    assert recommendations.status_code == 200
    report = recommendations.json()
    assert report["duplicates"]["count"] == 1
    assert report["missing_rows"]["count"] == 1
    operations = [
        next(item["operation"] for item in report["recommendations"] if item["issue"] == "duplicate_rows"),
        {"action": "missing_category", "column": "category"},
    ]
    plan = {"operations": operations}
    preview = client.post(f"{cleaning_url}/preview", json=plan)
    assert preview.status_code == 200, preview.text
    before_apply = preview.json()
    assert before_apply["comparison"]["before"]["rows"] == 4
    assert before_apply["comparison"]["after"]["rows"] == 3
    assert before_apply["operations"][1]["after"][0]["values"] == {"category": "Missing"}
    token = before_apply["preview_token"]
    assert client.get(dataset_url).json()["current_version"] == 1
    assert client.post(f"{cleaning_url}/apply", json={**plan, "approved": False, "preview_token": token}).status_code == 409
    changed = {"operations": [{"action": "remove_duplicates"}], "approved": True, "preview_token": token}
    assert client.post(f"{cleaning_url}/apply", json=changed).status_code == 409

    approved = {**plan, "approved": True, "preview_token": token}
    applied = client.post(f"{cleaning_url}/apply", json=approved)
    assert applied.status_code == 201, applied.text
    assert applied.json()["version"] == 2
    assert client.post(f"{cleaning_url}/apply", json=approved).status_code == 409
    assert client.get(f"{dataset_url}/profile").json()["profile"]["missing_value_count"] == 0
    assert client.get(f"{dataset_url}/preview").json()["data"][-1]["category"] == "Missing"

    revert = {"operations": [{"action": "revert_original"}]}
    preview = client.post(f"{cleaning_url}/preview", json=revert)
    assert preview.status_code == 200, preview.text
    restored = client.post(f"{cleaning_url}/apply", json={
        **revert, "approved": True, "preview_token": preview.json()["preview_token"],
    })
    assert restored.status_code == 201, restored.text
    assert restored.json()["version"] == 3
    history = client.get(f"{cleaning_url}/history").json()
    assert [version["version"] for version in history["versions"]] == [1, 2, 3]
    assert history["versions"][2]["operations"][0]["action"] == "revert_original"
    assert client.get(f"{dataset_url}/profile").json()["profile"]["duplicate_row_count"] == 1
    assert client.get(f"{dataset_url}/preview").json()["data"][-1]["category"] is None
    assert source.read_bytes() == original
    assert (source_dir / "normalized.parquet").read_bytes() == initial_parquet
    assert len(list((source_dir / "versions").glob("*.parquet"))) == 2
    assert client.delete(dataset_url).status_code == 204
    assert client.get(f"{cleaning_url}/history").status_code == 404
    assert not source_dir.exists()
