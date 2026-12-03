"""Escáner de seguridad OWASP 2025 para Career Sync Agent."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


SKIP_DIRS = {
    ".venv",
    "venv",
    ".git",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    "logs",
}

REQUIRED_IGNORE_RULES = [
    ".env",
    ".env.*",
    "!.env.example",
    "token.json",
    "credentials.json",
    "client_secret*.json",
    "*.pem",
    "*.key",
    "*.db",
    "*.sqlite",
    "*.sqlite3",
    "*.mp3",
    "*.ogg",
    "*.wav",
    "config/user_data_*/",
    "config/user_data_linkedin/",
    "config/user_data_indeed/",
    "logs/",
    "*.log",
    "docs/*.docx",
    "docs/*.pdf",
    "data/cv_master_es.json",
    "data/cv_master_en.json",
    "data/memory/",
    "data/memory/*",
    "state.json",
    "diff_proposed.json",
    "scratch_*.py",
    ".venv/",
    "__pycache__/",
    "*.pyc",
    ".pytest_cache/",
]

SECRET_PATTERNS = [
    ("Google/Gemini API Key", re.compile(r"AIza[0-9A-Za-z\-_]{20,}")),
    ("GitHub OAuth Token", re.compile(r"gho_[0-9A-Za-z]{20,}")),
    ("GitHub Personal Access Token", re.compile(r"ghp_[0-9A-Za-z]{20,}")),
    ("API Key sk-", re.compile(r"sk-[0-9A-Za-z]{20,}")),
    ("Telegram Bot Token", re.compile(r"\d{8,10}:AA[0-9A-Za-z_-]{30,}")),
]


def _should_skip_rel(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    if any(p in SKIP_DIRS or p.startswith("user_data_") for p in parts):
        return True
    if rel_posix.startswith("data/memory/") or rel_posix == "data/memory":
        return True
    return False


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def _iter_source_files(root: Path, extensions: set[str]) -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        dirnames[:] = [
            d
            for d in dirnames
            if d not in SKIP_DIRS
            and not d.startswith("user_data_")
            and not (rel_dir == "data" and d == "memory")
        ]
        for fname in filenames:
            p = Path(dirpath) / fname
            if p.suffix.lower() not in extensions:
                continue
            rel = p.relative_to(root).as_posix()
            if _should_skip_rel(rel):
                continue
            files.append(p)
    return sorted(files)


def _check_secrets(root: Path, findings: list[dict[str, Any]]) -> dict[str, Any]:
    excluded_json = {
        "data/cv_master_es.json",
        "data/cv_master_en.json",
        "state.json",
        "diff_proposed.json",
    }
    count_before = len(findings)
    for path in _iter_source_files(root, {".py", ".js", ".html", ".json"}):
        rel = path.relative_to(root).as_posix()
        if rel in excluded_json:
            continue
        content = _read_text(path)
        for line_no, line in enumerate(content.splitlines(), start=1):
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(
                        {
                            "check": "secrets_scan",
                            "severity": "critical",
                            "file": rel,
                            "line": line_no,
                            "message": f"Posible secreto hardcodeado detectado ({label}).",
                        }
                    )
    passed = len(findings) == count_before
    return {
        "id": "secrets_scan",
        "name": "Detección de secretos hardcodeados",
        "passed": passed,
        "details": "Sin secretos expuestos." if passed else "Se detectaron posibles tokens o claves.",
    }


def _check_ignore_files(root: Path, findings: list[dict[str, Any]]) -> dict[str, Any]:
    count_before = len(findings)
    for filename in (".gitignore", ".dockerignore"):
        fpath = root / filename
        if not fpath.exists():
            findings.append(
                {
                    "check": "ignore_files",
                    "severity": "high",
                    "file": filename,
                    "line": 0,
                    "message": f"Falta el archivo obligatorio {filename}.",
                }
            )
            continue
        lines = {
            ln.strip()
            for ln in _read_text(fpath).splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        }
        missing = [rule for rule in REQUIRED_IGNORE_RULES if rule not in lines]
        if missing:
            findings.append(
                {
                    "check": "ignore_files",
                    "severity": "high",
                    "file": filename,
                    "line": 0,
                    "message": f"Faltan reglas críticas en {filename}: {', '.join(missing)}",
                }
            )
    passed = len(findings) == count_before
    return {
        "id": "ignore_files",
        "name": "Reglas en .gitignore y .dockerignore",
        "passed": passed,
        "details": "Reglas OWASP completas." if passed else "Reglas faltantes en archivos ignore.",
    }


def _is_sensitive_tracked_path(rel_posix: str) -> bool:
    name = rel_posix.rsplit("/", 1)[-1]
    if rel_posix == ".env" or (name.startswith(".env.") and rel_posix != ".env.example"):
        return True
    if "user_data_" in rel_posix or rel_posix.startswith("logs/") or rel_posix.endswith(".log"):
        return True
    if rel_posix.startswith("docs/") and rel_posix.lower().endswith((".docx", ".pdf")):
        return True
    if rel_posix in {
        "data/cv_master_es.json",
        "data/cv_master_en.json",
        "state.json",
        "diff_proposed.json",
        "token.json",
        "credentials.json",
    }:
        return True
    if rel_posix.startswith("data/memory/") or name.startswith("client_secret"):
        return True
    if name.startswith("scratch_") and name.endswith(".py"):
        return True
    if rel_posix.lower().endswith((".pem", ".key", ".db", ".sqlite", ".sqlite3", ".mp3", ".ogg", ".wav")):
        return True
    return False


def _check_git_tracked(root: Path, findings: list[dict[str, Any]]) -> dict[str, Any]:
    if not (root / ".git").exists():
        return {
            "id": "git_tracked_secrets",
            "name": "Archivos sensibles rastreados en Git",
            "passed": True,
            "details": "Repositorio .git no inicializado; verificación omitida.",
        }
    res = subprocess.run(
        ["git", "ls-files"],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        findings.append(
            {
                "check": "git_tracked_secrets",
                "severity": "medium",
                "file": ".git",
                "line": 0,
                "message": f"Error al ejecutar git ls-files: {res.stderr.strip()}",
            }
        )
        return {
            "id": "git_tracked_secrets",
            "name": "Archivos sensibles rastreados en Git",
            "passed": False,
            "details": "No se pudo consultar git ls-files.",
        }
    count_before = len(findings)
    for line in res.stdout.splitlines():
        rel = line.strip().replace("\\", "/")
        if rel and _is_sensitive_tracked_path(rel):
            findings.append(
                {
                    "check": "git_tracked_secrets",
                    "severity": "critical",
                    "file": rel,
                    "line": 0,
                    "message": f"Archivo sensible rastreado por Git: {rel}",
                }
            )
    passed = len(findings) == count_before
    return {
        "id": "git_tracked_secrets",
        "name": "Archivos sensibles rastreados en Git",
        "passed": passed,
        "details": "0 archivos sensibles rastreados." if passed else "Existen archivos sensibles en Git.",
    }


def _check_app_hardening(root: Path, findings: list[dict[str, Any]]) -> dict[str, Any]:
    app_path = root / "app.py"
    if not app_path.exists():
        findings.append(
            {
                "check": "fastapi_hardening",
                "severity": "high",
                "file": "app.py",
                "line": 0,
                "message": "No existe app.py para validar binding 127.0.0.1 y cabeceras.",
            }
        )
        return {
            "id": "fastapi_hardening",
            "name": "Hardening de FastAPI (127.0.0.1 y cabeceras)",
            "passed": False,
            "details": "app.py no encontrado.",
        }
    content = _read_text(app_path)
    count_before = len(findings)
    if "0.0.0.0" in content:
        findings.append(
            {
                "check": "fastapi_hardening",
                "severity": "critical",
                "file": "app.py",
                "line": 0,
                "message": "Binding inseguro 0.0.0.0 detectado en app.py.",
            }
        )
    if not re.search(r"""host\s*=\s*["']127\.0\.0\.1["']""", content):
        findings.append(
            {
                "check": "fastapi_hardening",
                "severity": "high",
                "file": "app.py",
                "line": 0,
                "message": 'Falta host="127.0.0.1" explícito en app.py.',
            }
        )
    for header in ("X-Content-Type-Options", "X-Frame-Options", "Content-Security-Policy"):
        if header not in content:
            findings.append(
                {
                    "check": "fastapi_hardening",
                    "severity": "high",
                    "file": "app.py",
                    "line": 0,
                    "message": f"Falta cabecera de seguridad obligatoria en app.py: {header}",
                }
            )
    passed = len(findings) == count_before
    return {
        "id": "fastapi_hardening",
        "name": "Hardening de FastAPI (127.0.0.1 y cabeceras)",
        "passed": passed,
        "details": "Binding local y cabeceras verificadas." if passed else "Fallos de hardening en app.py.",
    }


def _check_frontend_dom(root: Path, findings: list[dict[str, Any]]) -> dict[str, Any]:
    static_dir = root / "static"
    if not static_dir.exists():
        findings.append(
            {
                "check": "frontend_dom_safety",
                "severity": "high",
                "file": "static/",
                "line": 0,
                "message": "No existe el directorio static/.",
            }
        )
        return {
            "id": "frontend_dom_safety",
            "name": "Seguridad DOM en frontend (Zero innerHTML/eval)",
            "passed": False,
            "details": "Directorio static/ no encontrado.",
        }
    targets = sorted(
        list(static_dir.rglob("*.js")) + list(static_dir.rglob("*.html"))
    )
    if not targets:
        findings.append(
            {
                "check": "frontend_dom_safety",
                "severity": "high",
                "file": "static/",
                "line": 0,
                "message": "No hay archivos .js o .html en static/.",
            }
        )
        return {
            "id": "frontend_dom_safety",
            "name": "Seguridad DOM en frontend (Zero innerHTML/eval)",
            "passed": False,
            "details": "Sin archivos frontend en static/.",
        }
    forbidden = [
        ("innerHTML", re.compile(r"\binnerHTML\b")),
        ("outerHTML", re.compile(r"\bouterHTML\b")),
        ("insertAdjacentHTML", re.compile(r"\binsertAdjacentHTML\b")),
        ("document.write", re.compile(r"\bdocument\.write\b")),
        ("eval(", re.compile(r"\beval\s*\(")),
    ]
    count_before = len(findings)
    for path in targets:
        rel = path.relative_to(root).as_posix()
        for line_no, line in enumerate(_read_text(path).splitlines(), start=1):
            for label, pattern in forbidden:
                if pattern.search(line):
                    findings.append(
                        {
                            "check": "frontend_dom_safety",
                            "severity": "high",
                            "file": rel,
                            "line": line_no,
                            "message": f"Uso inseguro en DOM/JS ({label}) en {rel}.",
                        }
                    )
    passed = len(findings) == count_before
    return {
        "id": "frontend_dom_safety",
        "name": "Seguridad DOM en frontend (Zero innerHTML/eval)",
        "passed": passed,
        "details": "DOM seguro sin inyección HTML/eval." if passed else "Se detectaron primitivas DOM inseguras.",
    }


def _check_python_unsafe(root: Path, findings: list[dict[str, Any]]) -> dict[str, Any]:
    count_before = len(findings)
    patterns = [
        ("shell=True", re.compile(r"\bshell\s*=\s*True\b")),
        ("os.system(", re.compile(r"\bos\.system\s*\(")),
        ("pickle.loads(", re.compile(r"\bpickle\.loads\s*\(")),
        ("hashlib.md5(", re.compile(r"\bhashlib\.md5\s*\(")),
    ]
    yaml_load_re = re.compile(r"\byaml\.load\s*\(")
    for path in _iter_source_files(root, {".py"}):
        rel = path.relative_to(root).as_posix()
        if rel == "security_scan.py":
            continue
        for line_no, line in enumerate(_read_text(path).splitlines(), start=1):
            for label, pattern in patterns:
                if pattern.search(line):
                    findings.append(
                        {
                            "check": "python_unsafe_calls",
                            "severity": "high",
                            "file": rel,
                            "line": line_no,
                            "message": f"Patrón inseguro detectado ({label}) en {rel}.",
                        }
                    )
            if yaml_load_re.search(line) and "SafeLoader" not in line:
                findings.append(
                    {
                        "check": "python_unsafe_calls",
                        "severity": "high",
                        "file": rel,
                        "line": line_no,
                        "message": f"yaml.load() sin SafeLoader detectado en {rel}.",
                    }
                )
    passed = len(findings) == count_before
    return {
        "id": "python_unsafe_calls",
        "name": "Ausencia de llamadas inseguras en Python",
        "passed": passed,
        "details": "Código Python libre de llamadas peligrosas." if passed else "Se detectaron patrones inseguros en Python.",
    }


def _check_telegram_bot(root: Path, findings: list[dict[str, Any]]) -> dict[str, Any]:
    tg_path = root / "telegram_bot.py"
    if not tg_path.exists():
        findings.append(
            {
                "check": "telegram_zero_trust",
                "severity": "high",
                "file": "telegram_bot.py",
                "line": 0,
                "message": "No existe telegram_bot.py.",
            }
        )
        return {
            "id": "telegram_zero_trust",
            "name": "Controles Zero-Trust en telegram_bot.py",
            "passed": False,
            "details": "telegram_bot.py no encontrado.",
        }
    content = _read_text(tg_path)
    count_before = len(findings)
    for token in ("TELEGRAM_ALLOWED_USER_ID", "tempfile", "finally", "sanitize_gemini_text"):
        if token not in content:
            findings.append(
                {
                    "check": "telegram_zero_trust",
                    "severity": "high",
                    "file": "telegram_bot.py",
                    "line": 0,
                    "message": f"Falta control obligatorio '{token}' en telegram_bot.py.",
                }
            )
    passed = len(findings) == count_before
    return {
        "id": "telegram_zero_trust",
        "name": "Controles Zero-Trust en telegram_bot.py",
        "passed": passed,
        "details": "Allowlist, limpieza de audio y sanitización presentes." if passed else "Faltan controles en telegram_bot.py.",
    }


def _check_tests_quota_isolation(root: Path, findings: list[dict[str, Any]]) -> dict[str, Any]:
    tests_dir = root / "tests"
    if not tests_dir.exists():
        findings.append(
            {
                "check": "tests_quota_isolation",
                "severity": "high",
                "file": "tests/",
                "line": 0,
                "message": "No existe el directorio tests/.",
            }
        )
        return {
            "id": "tests_quota_isolation",
            "name": "Pruebas automatizadas y aislamiento de cuota",
            "passed": False,
            "details": "Directorio tests/ no encontrado.",
        }
    test_files = sorted(tests_dir.glob("test_*.py"))
    count_before = len(findings)
    if not test_files:
        findings.append(
            {
                "check": "tests_quota_isolation",
                "severity": "high",
                "file": "tests/",
                "line": 0,
                "message": "No se encontraron archivos test_*.py en tests/.",
            }
        )
    combined_tests = "\n".join(_read_text(p) for p in sorted(tests_dir.glob("*.py")))
    for token in ("monkeypatch", "GOOGLE_API_KEY", "GEMINI_API_KEY"):
        if token not in combined_tests:
            findings.append(
                {
                    "check": "tests_quota_isolation",
                    "severity": "high",
                    "file": "tests/conftest.py",
                    "line": 0,
                    "message": f"Falta aislamiento obligatorio '{token}' en tests/.",
                }
            )
    passed = len(findings) == count_before
    return {
        "id": "tests_quota_isolation",
        "name": "Pruebas automatizadas y aislamiento de cuota",
        "passed": passed,
        "details": f"{len(test_files)} suites de prueba con aislamiento de API keys." if passed else "Falta cobertura o aislamiento en tests/.",
    }


def _check_craft_mark(root: Path, findings: list[dict[str, Any]]) -> dict[str, Any]:
    targets = [
        "static/logo.svg",
        "static/index.html",
        "static/manifest.json",
        "pyproject.toml",
    ]
    count_before = len(findings)
    for rel in targets:
        fpath = root / rel
        if not fpath.exists():
            findings.append(
                {
                    "check": "craft_mark",
                    "severity": "medium",
                    "file": rel,
                    "line": 0,
                    "message": f"Falta archivo esperado para marca de orfebre: {rel}",
                }
            )
            continue
        if "FC-AGY-01" not in _read_text(fpath):
            findings.append(
                {
                    "check": "craft_mark",
                    "severity": "medium",
                    "file": rel,
                    "line": 0,
                    "message": f"Falta marca de orfebre FC-AGY-01 en {rel}.",
                }
            )
    passed = len(findings) == count_before
    return {
        "id": "craft_mark",
        "name": "Marca de orfebre FC-AGY-01",
        "passed": passed,
        "details": "Firma FC-AGY-01 verificada en los 4 artefactos." if passed else "Falta firma FC-AGY-01 en algún artefacto.",
    }


def run_security_scan(base_dir: str | None = None) -> dict[str, Any]:
    """Ejecuta todos los chequeos de seguridad OWASP 2025 sobre el proyecto."""
    root = Path(base_dir).resolve() if base_dir else Path(__file__).resolve().parent
    findings: list[dict[str, Any]] = []

    checks = [
        _check_secrets(root, findings),
        _check_ignore_files(root, findings),
        _check_git_tracked(root, findings),
        _check_app_hardening(root, findings),
        _check_frontend_dom(root, findings),
        _check_python_unsafe(root, findings),
        _check_telegram_bot(root, findings),
        _check_tests_quota_isolation(root, findings),
        _check_craft_mark(root, findings),
    ]

    passed_checks = sum(1 for c in checks if c["passed"])
    failed_checks = len(checks) - passed_checks
    passed = failed_checks == 0 and len(findings) == 0

    return {
        "passed": passed,
        "summary": {
            "base_dir": str(root),
            "total_checks": len(checks),
            "passed_checks": passed_checks,
            "failed_checks": failed_checks,
            "total_findings": len(findings),
        },
        "checks": checks,
        "findings": findings,
    }


def main() -> int:
    result = run_security_scan()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
