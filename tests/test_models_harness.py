"""Pruebas unitarias para models.py y harness.py sin consumo de cuota ni archivos reales."""

from __future__ import annotations

import hashlib
import os
from types import SimpleNamespace

import pytest

import harness
from models import CVMaster, Contacto, SyncRequest


def test_cvmaster_validates_with_github(sample_cv_es_dict: dict) -> None:
    cv = CVMaster.model_validate(sample_cv_es_dict)
    assert cv.contacto.github == "github.com/fredy-camargo"
    assert cv.nombre == "FREDY CAMARGO TEST"


def test_contacto_github_is_optional() -> None:
    c = Contacto(
        email="demo@example.com",
        telefono="+57 300 0000000",
        ubicacion="Bogotá, Colombia",
        linkedin="linkedin.com/in/demo",
    )
    assert c.github is None


def test_sync_request_defaults() -> None:
    req = SyncRequest()
    assert req.dry_run is True
    assert req.confirm is False
    assert req.lang == "es"


def test_load_state_corrupt_json_no_recursion(isolate_env_and_paths: dict) -> None:
    state_path = isolate_env_and_paths["state_file"]
    state_path.write_text("{json_corrupto_sin_cierre", encoding="utf-8")

    state = harness.load_state()
    assert isinstance(state, dict)
    assert "cv_hashes" in state
    assert "portals" in state
    assert state["portals"]["linkedin"]["status"] == "pending"


def test_load_memories_corrupt_json_no_recursion(isolate_env_and_paths: dict) -> None:
    mem_dir = isolate_env_and_paths["memory_dir"]
    (mem_dir / "memory_translator.json").write_text("{{{bad", encoding="utf-8")
    (mem_dir / "memory_orchestrator.json").write_text("[1, 2", encoding="utf-8")

    agent_mem = harness.load_agent_memory("translator")
    orch_mem = harness.load_orchestrator_memory()
    assert agent_mem["agent_name"] == "translator"
    assert orch_mem["project_name"] == "CV_Fredy"


def test_get_file_hash_uses_sha256(tmp_path) -> None:
    target = tmp_path / "archivo.txt"
    payload = b"cv-fredy-sha256-check"
    target.write_bytes(payload)

    expected = hashlib.sha256(payload).hexdigest()
    assert harness.get_file_hash(str(target)) == expected
    assert len(expected) == 64
    assert harness.get_file_hash(str(tmp_path / "no_existe.txt")) == ""


def test_load_env_does_not_override_monkeypatch(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text('GEMINI_API_KEY="valor_en_archivo"\nCUSTOM_TEST_VAR=\'hola\'\n', encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.delenv("CUSTOM_TEST_VAR", raising=False)

    harness.load_env(str(env_file))
    assert os.environ["GEMINI_API_KEY"] == ""
    assert os.environ["CUSTOM_TEST_VAR"] == "hola"


def test_sanitize_gemini_text_discards_extras_and_signatures() -> None:
    raw_blocks = [
        {"type": "text", "text": "Respuesta limpia", "extras": {"signature": "abc123"}},
        {"type": "thinking", "text": "pensamiento oculto", "thought": True},
        {"type": "signature", "signature": "xyz999"},
    ]
    assert harness.sanitize_gemini_text(raw_blocks) == "Respuesta limpia"

    fake_response = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(
                    parts=[
                        SimpleNamespace(text="Pensamiento interno", thought=True, thought_signature="sig"),
                        SimpleNamespace(text="Texto final útil", thought=False, extras={"signature": "s1"}),
                    ]
                )
            )
        ]
    )
    assert harness.sanitize_gemini_text(fake_response) == "Texto final útil"


@pytest.mark.parametrize(
    "bad_query",
    ["*", "all", "in:anywhere", "in:inbox", "DROP TABLE users", "delete * from cv", "   "],
)
def test_check_destructive_guardrail_blocks_wildcards(bad_query: str) -> None:
    with pytest.raises(ValueError):
        harness.check_destructive_guardrail(bad_query)


def test_check_destructive_guardrail_allows_safe_query() -> None:
    harness.check_destructive_guardrail("Resumen de experiencia en Python y Power BI")


def test_quota_env_is_isolated() -> None:
    assert os.environ.get("GOOGLE_API_KEY") == ""
    assert os.environ.get("GEMINI_API_KEY") == ""
