"""Pruebas de integración para FastAPI (app.py) con TestClient y aislamiento total."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app as app_module


@pytest.fixture
def client(
    isolate_env_and_paths: dict,
    sample_cv_es_dict: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> TestClient:
    root: Path = isolate_env_and_paths["root"]
    data_dir: Path = isolate_env_and_paths["data_dir"]
    (data_dir / "cv_master_es.json").write_text(
        json.dumps(sample_cv_es_dict, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(app_module, "BASE_DIR", str(root), raising=False)
    return TestClient(app_module.app)


def test_health_endpoint_and_security_headers(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "craft": "FC-AGY-01"}

    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "no-referrer"
    csp = resp.headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp


def test_status_endpoint_never_leaks_secrets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fake-token-unit-test-secret")
    resp = client.get("/api/status")
    assert resp.status_code == 200
    body = resp.json()
    assert "portals" in body
    assert "cv_hashes" in body
    assert body["integrations"]["telegram_bot_token_configured"] is True
    assert body["integrations"]["gemini_api_key_configured"] is False
    assert "fake-token-unit-test-secret" not in resp.text


def test_get_cv_es_success_and_reject_invalid_lang(client: TestClient) -> None:
    resp_es = client.get("/api/cv/es")
    assert resp_es.status_code == 200
    data = resp_es.json()
    assert data["nombre"] == "FREDY CAMARGO TEST"
    assert data["contacto"]["github"] == "github.com/fredy-camargo"

    resp_fr = client.get("/api/cv/fr")
    assert resp_fr.status_code == 400


def test_download_blocks_path_traversal_and_invalid_lang(client: TestClient) -> None:
    for bad_path in (
        "/api/docs/fr/download",
        "/api/docs/..%2F..%2F.env/download",
        "/api/docs/../../.env/download",
        "/api/docs/..%5C..%5C.env/download",
    ):
        resp = client.get(bad_path)
        assert resp.status_code in (400, 404)
        assert "GEMINI_API_KEY" not in resp.text


def test_sync_linkedin_requires_explicit_confirm(client: TestClient) -> None:
    resp = client.post(
        "/api/actions/sync/linkedin",
        json={"dry_run": False, "confirm": False, "lang": "es"},
    )
    assert resp.status_code == 400
    assert "confirm" in resp.json()["detail"].lower()


def test_sync_linkedin_dry_run_uses_mocked_orchestrator(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: dict = {}

    def fake_sync(portal: str, dry_run: bool = True, auto_approve: bool = False, interactive: bool = False):
        called.update(
            portal=portal,
            dry_run=dry_run,
            auto_approve=auto_approve,
            interactive=interactive,
        )
        return {"portal": portal, "status": "preview", "dry_run": dry_run, "changes_count": 1}

    monkeypatch.setattr(app_module, "run_portal_sync", fake_sync)
    resp = client.post(
        "/api/actions/sync/linkedin",
        json={"dry_run": True, "confirm": False, "lang": "es"},
    )
    assert resp.status_code == 200
    assert called == {
        "portal": "linkedin",
        "dry_run": True,
        "auto_approve": False,
        "interactive": False,
    }
