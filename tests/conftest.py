"""Fixtures globales de pytest con aislamiento estricto de cuota y rutas."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture(autouse=True)
def isolate_env_and_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Aísla variables sensibles y rutas de escritura para evitar consumo de cuota o mutar producción."""
    for var in (
        "GOOGLE_API_KEY",
        "GEMINI_API_KEY",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_ALLOWED_USER_ID",
        "LINKEDIN_USERNAME",
        "LINKEDIN_PASSWORD",
        "INDEED_USERNAME",
        "INDEED_PASSWORD",
    ):
        monkeypatch.setenv(var, "")

    data_dir = tmp_path / "data"
    memory_dir = data_dir / "memory"
    logs_dir = tmp_path / "logs"
    docs_dir = tmp_path / "docs"
    config_dir = tmp_path / "config"
    for d in (data_dir, memory_dir, logs_dir, docs_dir, config_dir):
        d.mkdir(parents=True, exist_ok=True)

    state_file = tmp_path / "state.json"
    diff_file = tmp_path / "diff_proposed.json"

    import harness
    import orchestrator

    monkeypatch.setattr(harness, "BASE_DIR", str(tmp_path), raising=False)
    monkeypatch.setattr(harness, "DATA_DIR", str(data_dir), raising=False)
    monkeypatch.setattr(harness, "MEMORY_DIR", str(memory_dir), raising=False)
    monkeypatch.setattr(harness, "LOG_DIR", str(logs_dir), raising=False)
    monkeypatch.setattr(harness, "DOCS_DIR", str(docs_dir), raising=False)
    monkeypatch.setattr(harness, "STATE_FILE", str(state_file), raising=False)
    monkeypatch.setattr(harness, "DIFF_FILE", str(diff_file), raising=False)
    monkeypatch.setattr(orchestrator, "DATA_DIR", str(data_dir), raising=False)
    monkeypatch.setattr(orchestrator, "DOCS_DIR", str(docs_dir), raising=False)

    return {
        "root": tmp_path,
        "data_dir": data_dir,
        "memory_dir": memory_dir,
        "logs_dir": logs_dir,
        "docs_dir": docs_dir,
        "config_dir": config_dir,
        "state_file": state_file,
        "diff_file": diff_file,
    }


@pytest.fixture
def sample_cv_es_dict() -> dict:
    """Retorna un CVMaster ficticio válido en español con GitHub."""
    return {
        "nombre": "FREDY CAMARGO TEST",
        "titulo_profesional": "Financial Data Scientist | IA & Business Intelligence",
        "resumen": "Especialista en analítica financiera, automatización en Python, SQL y Power BI.",
        "contacto": {
            "email": "fredy.test@example.com",
            "telefono": "+57 300 0000000",
            "ubicacion": "Bogotá, Colombia",
            "linkedin": "linkedin.com/in/fredy-andres-camargo-fc",
            "github": "github.com/fredy-camargo",
        },
        "experiencia": [
            {
                "cargo": "Especialista de Inteligencia de Negocios",
                "empresa": "Empresa Demo S.A.",
                "ubicacion": "Bogotá, Colombia",
                "fecha_inicio": "2024-01",
                "fecha_fin": "presente",
                "logros": [
                    "Reduje en 80% el tiempo de cierre analítico mediante flujos automatizados en Python y SQL."
                ],
            }
        ],
        "educacion": [
            {
                "titulo": "Maestría en Analítica de Datos",
                "institucion": "Universidad Demo",
                "ubicacion": "Bogotá, Colombia",
                "fecha_inicio": "2024-07",
                "fecha_fin": "presente",
                "detalles": ["Modelado predictivo y aprendizaje automático aplicado."],
            }
        ],
        "skills": [
            {"categoria": "Lenguajes y Datos", "habilidades": ["Python", "SQL", "Power BI"]}
        ],
        "idiomas": [
            {"nombre": "Español", "nivel": "Nativo"},
            {"nombre": "Inglés", "nivel": "B1"},
        ],
        "certificaciones": [
            {"nombre": "Python for Data Science", "emisor": "Demo Academy", "fecha": "2024-05"}
        ],
    }


@pytest.fixture
def sample_cv_en_dict() -> dict:
    """Retorna un CVMaster ficticio válido en inglés con GitHub."""
    return {
        "nombre": "FREDY CAMARGO TEST",
        "titulo_profesional": "Financial Data Scientist | AI & Business Intelligence",
        "resumen": "Specialist in financial analytics, Python automation, SQL, and Power BI.",
        "contacto": {
            "email": "fredy.test@example.com",
            "telefono": "+57 300 0000000",
            "ubicacion": "Bogotá, Colombia",
            "linkedin": "linkedin.com/in/fredy-andres-camargo-fc",
            "github": "https://github.com/fredy-camargo",
        },
        "experiencia": [
            {
                "cargo": "Business Intelligence Specialist",
                "empresa": "Demo Corp",
                "ubicacion": "Bogotá, Colombia",
                "fecha_inicio": "2024-01",
                "fecha_fin": "present",
                "logros": [
                    "Reduced analytical closing cycle time by 80% through automated Python and SQL pipelines."
                ],
            }
        ],
        "educacion": [
            {
                "titulo": "Master in Data Analytics",
                "institucion": "Demo University",
                "ubicacion": "Bogotá, Colombia",
                "fecha_inicio": "2024-07",
                "fecha_fin": "present",
                "detalles": ["Predictive modeling and applied machine learning."],
            }
        ],
        "skills": [
            {"categoria": "Languages & Data", "habilidades": ["Python", "SQL", "Power BI"]}
        ],
        "idiomas": [
            {"nombre": "Spanish", "nivel": "Native"},
            {"nombre": "English", "nivel": "B1"},
        ],
        "certificaciones": [
            {"nombre": "Python for Data Science", "emisor": "Demo Academy", "fecha": "2024-05"}
        ],
    }
