"""Isolated authenticated API fixtures. Provider calls are disabled by default."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import auth
from app.api.datasets import get_storage_root, get_upload_limit
from app.config import Settings
from app.core.llm.factory import get_llm_provider
from app.core.llm.groq_provider import GroqProvider
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.services.ai_tasks import AITasks, get_ai_tasks

TEST_PASSWORD = "fixture-passphrase-2026"


@pytest.fixture
def anonymous_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False)

    def override_db():
        with session() as db:
            yield db

    monkeypatch.setattr("app.main.initialize_database", lambda: None)
    monkeypatch.setattr(auth, "_local_attempts", {})
    monkeypatch.setattr(auth.settings, "auth_cookie_secure", False)
    monkeypatch.setattr(auth.settings, "auth_allow_registration", True)
    monkeypatch.setattr(auth.settings, "frontend_origin", "http://localhost:5173")
    provider = GroqProvider(Settings(_env_file=None, groq_api_key=""))
    tasks = AITasks(provider)
    app.dependency_overrides[get_llm_provider] = lambda: provider
    app.dependency_overrides[get_ai_tasks] = lambda: tasks
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_storage_root] = lambda: tmp_path / "storage"
    app.dependency_overrides[get_upload_limit] = lambda: 50 * 1024 * 1024
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.fixture
def client(anonymous_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(auth.settings, "expose_shared_provider_usage", True)
    response = anonymous_client.post("/api/auth/register?transport=bearer", json={
        "email": "owner@example.test", "password": TEST_PASSWORD,
    })
    assert response.status_code == 201, response.text
    anonymous_client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
    return anonymous_client
