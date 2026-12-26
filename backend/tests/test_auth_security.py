"""Verify authentication, tenant boundaries and input limits through the API."""

from app.config import settings
from app.database.session import get_db
from app.main import app
from app.models import User
from sqlalchemy import select

from tests.conftest import TEST_PASSWORD
from tests.test_datasets_api import FIXTURES

ORIGIN = {"Origin": "http://localhost:5173"}


def _register(client, email: str, transport: str = "bearer"):
    reply = client.post(f"/api/auth/register?transport={transport}", json={"email": email, "password": TEST_PASSWORD}, headers=ORIGIN)
    assert reply.status_code == 201, reply.text
    return reply


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_browser_session_hashes_password_and_checks_origin(anonymous_client):
    client = anonymous_client
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/datasets").status_code == 401
    assert client.get("/api/analytics/history").status_code == 401
    reply = _register(client, "Example@sample.test", "cookie")
    assert reply.json()["user"]["email"] == "example@sample.test"
    assert "access_token" not in reply.json()
    assert "httponly" in reply.headers["set-cookie"].lower()
    assert "samesite=strict" in reply.headers["set-cookie"].lower()
    database = app.dependency_overrides[get_db]()
    try:
        user = next(database).scalar(select(User))
        assert user.password_hash.startswith("$argon2id$")
        assert TEST_PASSWORD not in user.password_hash
    finally:
        database.close()
    assert client.get("/api/auth/me").status_code == 200
    assert client.post("/api/auth/logout").status_code == 403
    assert client.post("/api/auth/logout", headers={"Origin": "https://another.example"}).status_code == 403
    assert client.post("/api/auth/logout", headers=ORIGIN).status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    denied = client.post("/api/auth/login", json={"email": "example@sample.test", "password": "incorrect-password"})
    assert denied.status_code == 401
    invalid = client.post("/api/auth/login", json={"email": "example@sample.test", "password": "shortsecret"})
    assert invalid.status_code == 422
    assert "shortsecret" not in invalid.text
    assert client.post("/api/auth/login", json={"email": "example@sample.test", "password": TEST_PASSWORD}).status_code == 200


def test_owner_isolation_includes_conversations_workflows_and_history(anonymous_client):
    client = anonymous_client
    owner = _bearer(_register(client, "owner@example.test").json()["access_token"])
    visitor = _bearer(_register(client, "visitor@example.test").json()["access_token"])
    csv = (FIXTURES / "analytics_climate.csv").read_bytes()
    private = client.post("/api/datasets/upload", files={"file": ("private.csv", csv)}, headers=owner).json()["dataset_id"]
    base = f"/api/datasets/{private}"
    question = {"question": "What is the average rainfall?", "use_ai": False}
    result = client.post(base + "/analytics", json=question, headers=owner).json()
    assert result["status"] == "completed"
    run = result["execution_id"]
    for suffix in ("", "/profile", "/preview", "/semantic-profile", "/suggested-questions",
                   "/cleaning/recommendations", "/cleaning/history", f"/analytics/{run}", f"/workflows/{run}", f"/workflows/{run}/activity"):
        assert client.get(base + suffix, headers=visitor).status_code == 404, suffix
    assert client.delete(base, headers=visitor).status_code == 404
    assert client.post(base + "/analytics", json=question, headers=visitor).status_code == 404
    assert client.get("/api/datasets", headers=visitor).json() == []
    assert client.get("/api/analytics/history", headers=visitor).json() == []
    assert client.get("/api/analytics/history", headers=owner).json()[0]["execution_id"] == run
    own = client.post("/api/datasets/upload", files={"file": ("other.csv", csv)}, headers=visitor).json()["dataset_id"]
    reused = client.post(f"/api/datasets/{own}/analytics", json={**question, "conversation_id": result["conversation_id"]}, headers=visitor)
    assert reused.status_code == 404
    assert client.get("/api/llm/usage", headers=visitor).status_code == 404


def test_bearer_token_revocation_and_preflight(anonymous_client):
    client = anonymous_client
    headers = _bearer(_register(client, "bearer@example.test").json()["access_token"])
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    accepted = client.options("/api/datasets", headers={**ORIGIN, "Access-Control-Request-Method": "GET"})
    assert accepted.headers["access-control-allow-origin"] == ORIGIN["Origin"]
    denied = client.options("/api/datasets", headers={"Origin": "https://another.example", "Access-Control-Request-Method": "GET"})
    assert denied.status_code == 400
    assert "access-control-allow-origin" not in denied.headers
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_ingestion_shape_limits_and_request_cap(client, monkeypatch):
    monkeypatch.setattr(settings, "max_ingest_rows", 2)
    reply = client.post("/api/datasets/upload", files={"file": ("sample.csv", b"Value\n1\n2\n3\n")})
    assert reply.status_code == 422 and "configured row" in reply.text
    reply = client.post("/api/auth/login", content=b" " * (1024**2 + 1))
    assert reply.status_code == 413
    monkeypatch.setattr(settings, "max_xlsx_expanded_mb", 0)
    reply = client.post("/api/datasets/upload", files={"file": ("sample.xlsx", (FIXTURES / "sample.xlsx").read_bytes())})
    assert reply.status_code == 422 and "expansion limit" in reply.text
