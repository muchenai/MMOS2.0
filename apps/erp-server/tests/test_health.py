from types import SimpleNamespace
from unittest.mock import patch

from django.test import Client

from modules.assistant.api import health as assistant_health


def test_health_endpoint(client: Client) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "erp-server"}


def test_liveness_endpoint(client: Client) -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "erp-server"}


def test_readiness_endpoint_reports_dependencies(client: Client) -> None:
    with (
        patch("erp_server.health._database_ready", return_value=True),
        patch("erp_server.health._cache_ready", return_value=True),
    ):
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json()["checks"] == {"database": "ok", "cache": "ok"}


def test_readiness_endpoint_returns_503_when_dependency_is_down(client: Client) -> None:
    with (
        patch("erp_server.health._database_ready", return_value=True),
        patch("erp_server.health._cache_ready", return_value=False),
    ):
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_api_root_is_public(client: Client) -> None:
    response = client.get("/api/v1/")

    assert response.status_code == 200
    assert response.json()["openapi"] == "/api/v1/openapi.json"


def test_assistant_api_requires_authenticated_erp_actor(client: Client) -> None:
    denied = client.get("/api/v1/assistant/health")
    allowed = assistant_health(SimpleNamespace(user=SimpleNamespace(pk=42)))

    assert denied.status_code == 401
    assert allowed == {
        "status": "ok",
        "service": "erp-assistant",
        "actor_id": 42,
    }
