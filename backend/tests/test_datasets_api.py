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


def test_semantic_endpoints_cache_refresh_and_follow_cleaning(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    csv = (
        b"sample_id,harbor,year,water_temperature,oxygen_mg,observer_email\n"
        b"S1,North,2020,16,7,one@example.test\n"
        b"S2,North,2021,18,6,two@example.test\n"
        b"S3,South,2020,20,5,three@example.test\n"
        b"S4,South,2021,22,4,four@example.test\n"
        b"S5,North,2022,24,3,five@example.test\n"
        b"S6,South,2022,26,,six@example.test\n"
    )
    upload = client.post("/api/datasets/upload", files={"file": ("water.csv", csv)})
    assert upload.status_code == 201, upload.text
    dataset_id = upload.json()["dataset_id"]
    base = f"/api/datasets/{dataset_id}"
    profile_url = f"{base}/semantic-profile"

    response = client.get(profile_url)
    assert response.status_code == 200, response.text
    first = response.json()
    assert first["dataset_version"] == 1
    assert first["time_series_columns"] == ["year"]
    assert first["grouping_dimensions"] == ["harbor"]
    assert first["aggregation_columns"] == ["water_temperature", "oxygen_mg"]
    assert "one@example.test" not in response.text
    assert first["relationships"][0]["coefficient"] == -1

    from app.services import semantic_storage

    with monkeypatch.context() as cache_check:
        def unexpected_read(*args):
            pytest.fail("A cached semantic profile should not read Parquet again.")

        cache_check.setattr(semantic_storage, "read_current_dataframe", unexpected_read)
        assert client.get(profile_url).json() == first
        questions = client.get(f"{base}/suggested-questions").json()
        assert questions["suggested_questions"] == first["suggested_questions"]

    response = client.post(f"{profile_url}/refresh")
    assert response.status_code == 200, response.text
    refreshed = response.json()
    assert refreshed["generated_at"] != first["generated_at"]
    assert refreshed["dataset_version"] == 1
    assert refreshed["columns"] == first["columns"]

    plan = {"operations": [{"action": "constant_imputation", "column": "oxygen_mg", "value": 2}]}
    preview = client.post(f"{base}/cleaning/preview", json=plan)
    assert preview.status_code == 200, preview.text
    applied = client.post(f"{base}/cleaning/apply", json={
        **plan, "approved": True, "preview_token": preview.json()["preview_token"],
    })
    assert applied.status_code == 201, applied.text
    updated = client.get(profile_url).json()
    assert updated["dataset_version"] == 2
    assert updated["relationships"][0]["paired_rows"] == 6
    assert not any(item["kind"] == "data_quality" for item in updated["suggested_questions"])

    from sqlalchemy import select

    from app.models import DatasetSemanticProfile

    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    with sessionmaker(bind=engine)() as db:
        versions = db.scalars(select(DatasetSemanticProfile).order_by(DatasetSemanticProfile.dataset_version)).all()
        assert [entry.dataset_version for entry in versions] == [1, 2]
        assert versions[0].analysis["relationships"][0]["paired_rows"] == 5
    assert client.delete(base).status_code == 204
    assert client.get(profile_url).status_code == 404
    with sessionmaker(bind=engine)() as db:
        assert db.scalars(select(DatasetSemanticProfile)).all() == []
    engine.dispose()


def test_optional_groq_endpoints_reuse_version_and_send_only_metadata(client: TestClient) -> None:
    import json

    import httpx

    from app.config import Settings
    from app.core.llm.factory import get_llm_provider
    from app.core.llm.groq_provider import GroqProvider
    from app.services.ai_tasks import AITasks, get_ai_tasks
    from tests.test_groq_provider import completion

    calls = []

    def mocked_groq(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload)
        prompt = payload["messages"][-1]["content"]
        assert "secret.name@example.test" not in prompt
        assert "contact_email" not in prompt
        summary = json.loads(prompt)
        if "columns" in summary:
            assert "rows" in summary and "sample_values" not in prompt
            content = {"columns": [{"column_id": summary["columns"][0]["id"], "description": "Possible dataset measure."}]}
        else:
            assert "candidates" in summary
            content = {"choices": [{"recommendation_id": summary["candidates"][0]["id"], "rationale": "Review repeated records."}]}
        return completion(payload["model"], content)

    provider = GroqProvider(
        Settings(_env_file=None, groq_api_key="test-api-key"), transport=httpx.MockTransport(mocked_groq),
    )
    tasks = AITasks(provider)
    app.dependency_overrides[get_ai_tasks] = lambda: tasks
    app.dependency_overrides[get_llm_provider] = lambda: provider
    source = b"country,rainfall_mm,contact_email\nA,4,secret.name@example.test\nA,4,secret.name@example.test\nB,8,another@example.test\n"
    upload = client.post("/api/datasets/upload", files={"file": ("rain.csv", source)})
    assert upload.status_code == 201
    base = f"/api/datasets/{upload.json()['dataset_id']}"
    assert client.get(f"{base}/semantic-profile").status_code == 200
    assert not calls
    first = client.post(f"{base}/semantic-profile/interpret")
    assert first.status_code == 200, first.text
    assert first.json()["dataset_version"] == 1
    assert first.json()["items"][0]["column_name"] in {"country", "rainfall_mm"}
    assert first.json()["cached"] is False
    assert client.post(f"{base}/semantic-profile/interpret").json()["cached"] is True
    cleaning = client.post(f"{base}/cleaning/ai-recommendations")
    assert cleaning.status_code == 200, cleaning.text
    proposal = cleaning.json()["items"][0]["recommendation"]
    assert proposal["operation"]["action"] == "remove_duplicates"
    assert proposal["affected_records"] == 1
    assert proposal["requires_approval"] is True
    assert client.post(f"{base}/cleaning/ai-recommendations").json()["cached"] is True
    assert len(calls) == 2
    assert client.get(base).json()["current_version"] == 1
    assert sum(row["usage"]["total_tokens"] for row in client.get("/api/llm/usage").json()) == 104


def test_missing_groq_key_leaves_deterministic_apis_operational(client: TestClient) -> None:
    import httpx

    from app.config import Settings
    from app.core.llm.factory import get_llm_provider
    from app.core.llm.groq_provider import GroqProvider
    from app.services.ai_tasks import AITasks, get_ai_tasks

    def unexpected(request):
        pytest.fail("The missing-key test must not reach Groq.")

    provider = GroqProvider(Settings(_env_file=None, groq_api_key=""), transport=httpx.MockTransport(unexpected))
    app.dependency_overrides[get_llm_provider] = lambda: provider
    app.dependency_overrides[get_ai_tasks] = lambda: AITasks(provider)
    assert client.get("/api/llm/health").json()["status"] == "disabled"
    upload = client.post("/api/datasets/upload", files={"file": ("sample.csv", (FIXTURES / "sample.csv").read_bytes())})
    assert upload.status_code == 201
    base = f"/api/datasets/{upload.json()['dataset_id']}"
    unavailable = client.post(f"{base}/semantic-profile/interpret")
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"]["code"] == "missing_api_key"
    for path in ("preview", "profile", "semantic-profile", "cleaning/recommendations"):
        assert client.get(f"{base}/{path}").status_code == 200
