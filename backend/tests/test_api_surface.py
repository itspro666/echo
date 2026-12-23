"""The app builds and its routes exist (no database required)."""

from fastapi.testclient import TestClient

from app.main import create_app

app = create_app()
client = TestClient(app)


def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_request_id_header_is_returned():
    response = client.get("/api/v1/health")
    assert response.headers.get("x-request-id")


def test_protected_route_requires_a_token():
    response = client.get("/api/v1/memories")
    assert response.status_code == 401


def test_registration_requires_terms_acceptance():
    response = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Test User",
            "email": "test@example.com",
            "password": "a-very-long-password",
            "accepted_terms": False,
        },
    )
    assert response.status_code == 401


def test_openapi_lists_the_modules():
    schema = client.get("/openapi.json").json()
    paths = set(schema["paths"])
    for expected in (
        "/api/v1/auth/login",
        "/api/v1/chat",
        "/api/v1/chat/stream",
        "/api/v1/memories",
        "/api/v1/memories/{memory_id}/versions",
        "/api/v1/memories/{memory_id}/dispute",
        "/api/v1/memories/{memory_id}/resolve-conflict",
        "/api/v1/goals",
        "/api/v1/mood",
        "/api/v1/graph",
        "/api/v1/settings",
    ):
        assert expected in paths
