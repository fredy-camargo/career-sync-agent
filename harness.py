import os
import re
import json
import hashlib
from datetime import datetime
from typing import Dict, Any, Optional, List
from models import CVMaster, AgentMemory, AgentContext, OrchestratorMemory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
MEMORY_DIR = os.path.join(DATA_DIR, "memory")
LOG_DIR = os.path.join(BASE_DIR, "logs")
DOCS_DIR = os.path.join(BASE_DIR, "docs")
CONFIG_DIR = os.path.join(BASE_DIR, "config")
STATE_FILE = os.path.join(BASE_DIR, "state.json")

os.makedirs(MEMORY_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)


def project_path(*parts: str) -> str:
    """Construye una ruta absoluta segura dentro de BASE_DIR."""
    candidate = os.path.abspath(os.path.join(BASE_DIR, *parts))
    if os.path.commonpath([BASE_DIR, candidate]) != BASE_DIR:
        raise ValueError(f"Ruta fuera del directorio del proyecto no permitida: {candidate}")
    return candidate


def _strip_wrapping_quotes(value: str) -> str:
    val = value.strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        return val[1:-1]
    return val


def load_env(env_path: Optional[str] = None) -> None:
    """Carga variables desde .env sin sobreescribir variables ya definidas en os.environ."""
    target_path = env_path if env_path is not None else os.path.join(BASE_DIR, ".env")
    if not os.path.exists(target_path):
        return
    with open(target_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            clean_key = key.strip()
            if clean_key.startswith("export "):
                clean_key = clean_key[7:].strip()
            clean_val = _strip_wrapping_quotes(val)
            if clean_key:
                os.environ.setdefault(clean_key, clean_val)


# Inicializar entorno al importar harness sin pisar variables existentes
load_env()


def get_file_hash(filepath: str) -> str:
    """Calcula el hash SHA-256 de un archivo."""
    if not os.path.exists(filepath):
        return ""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _default_state() -> Dict[str, Any]:
    return {
        "last_sync_date": None,
        "cv_hashes": {
            "es": "",
            "en": "",
        },
        "portals": {
            "linkedin": {
                "status": "pending",
                "last_sync_date": None,
                "error_log": None,
                "last_successful_section": None,
            },
            "indeed": {
                "status": "pending",
                "last_sync_date": None,
                "error_log": None,
                "last_successful_section": None,
            },
        },
    }


def load_state() -> Dict[str, Any]:
    """Carga state.json de forma segura, retornando estructura limpia si falta o está corrupto."""
    if not os.path.exists(STATE_FILE):
        return _default_state()
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _default_state()
        return data
    except Exception:
        return _default_state()


def save_state(state: Dict[str, Any]) -> None:
    parent = os.path.dirname(STATE_FILE)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


def update_portal_state(
    portal: str,
    status: str,
    last_section: Optional[str] = None,
    error: Optional[str] = None,
) -> None:
    state = load_state()
    if "portals" not in state or not isinstance(state["portals"], dict):
        state["portals"] = {}
    if portal not in state["portals"]:
        state["portals"][portal] = {}

    state["portals"][portal]["status"] = status
    state["portals"][portal]["last_sync_date"] = datetime.now().isoformat()

    if last_section is not None:
        state["portals"][portal]["last_successful_section"] = last_section
    state["portals"][portal]["error_log"] = error

    save_state(state)


async def log_failure(portal: str, error_msg: str, page=None) -> None:
    os.makedirs(LOG_DIR, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    screenshot_path = os.path.join(LOG_DIR, f"screenshot_fail_{portal}_{timestamp}.png")

    print(f"[-] ERROR en portal {portal}: {error_msg}")

    if page:
        try:
            await page.screenshot(path=screenshot_path, full_page=True)
            print(f"[+] Captura de pantalla guardada en: {screenshot_path}")
        except Exception as e:
            print(f"[-] No se pudo capturar pantalla: {e}")

    log_entry = f"{datetime.now().isoformat()} - {portal} - ERROR: {error_msg}\n"
    with open(os.path.join(LOG_DIR, "execution.log"), "a", encoding="utf-8") as log_file:
        log_file.write(log_entry)

    update_portal_state(portal, "error", error=error_msg)


def log_info(message: str) -> None:
    os.makedirs(LOG_DIR, exist_ok=True)
    timestamp = datetime.now().isoformat()
    print(f"[INFO] {message}")
    with open(os.path.join(LOG_DIR, "execution.log"), "a", encoding="utf-8") as log_file:
        log_file.write(f"{timestamp} - INFO: {message}\n")


def _default_agent_memory(agent_name: str) -> Dict[str, Any]:
    default_objectives = {
        "translator": "Traducir el CV maestro del español al inglés con optimización ATS.",
        "doc_generator": "Generar documentos Word del CV (en español e inglés) optimizados para ATS.",
        "linkedin": "Sincronizar el perfil de LinkedIn con el CV maestro.",
        "portals": "Sincronizar portales adicionales (como Indeed) cargando el CV actualizado.",
    }
    default_focus = {
        "translator": "Mantener verbos de acción fuertes y coherencia con la terminología de Analítica de Datos.",
        "doc_generator": "Garantizar que el formato y los márgenes cumplan estrictamente con las guías ATS.",
        "linkedin": "Optimizar la sección Acerca de y agregar habilidades técnicas clave.",
        "portals": "Alinear el currículum subido con las versiones más recientes generadas.",
    }
    return {
        "agent_name": agent_name,
        "last_execution": None,
        "status": "pending",
        "context": {
            "objectives": default_objectives.get(agent_name, "Ejecutar tareas específicas del agente."),
            "current_focus": default_focus.get(agent_name, "Optimizar tareas locales."),
            "optimizations_made": [],
            "pending_improvements": [],
            "known_issues": [],
        },
        "metadata": {
            "version": "1.0",
            "created_at": datetime.now().isoformat(),
        },
    }


def load_agent_memory(agent_name: str) -> Dict[str, Any]:
    filepath = os.path.join(MEMORY_DIR, f"memory_{agent_name}.json")
    if not os.path.exists(filepath):
        return _default_agent_memory(agent_name)
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _default_agent_memory(agent_name)
        return data
    except Exception:
        filepath_backup = filepath + ".bak"
        try:
            if os.path.exists(filepath):
                os.replace(filepath, filepath_backup)
        except OSError:
            pass
        return _default_agent_memory(agent_name)


def save_agent_memory(agent_name: str, memory_data: Dict[str, Any]) -> None:
    os.makedirs(MEMORY_DIR, exist_ok=True)
    filepath = os.path.join(MEMORY_DIR, f"memory_{agent_name}.json")
    try:
        AgentMemory.model_validate(memory_data)
    except Exception as e:
        print(f"[-] Advertencia: La memoria de {agent_name} no cumple el esquema de validación: {e}")

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(memory_data, f, indent=2, ensure_ascii=False)


def _default_orchestrator_memory() -> Dict[str, Any]:
    return {
        "project_name": "CV_Fredy",
        "last_sync_date": None,
        "overall_status": "pending",
        "project_context": {
            "candidate_name": "Fredy Camargo",
            "target_role": "Coordinador Financiero / Analista de Datos",
            "global_improvements": (
                "Optimización ATS, alineación de habilidades y traducción profesional "
                "para mercados de habla hispana e inglesa."
            ),
            "agents_context_summary": {},
        },
        "execution_history": [],
    }


def load_orchestrator_memory() -> Dict[str, Any]:
    filepath = os.path.join(MEMORY_DIR, "memory_orchestrator.json")
    if not os.path.exists(filepath):
        return _default_orchestrator_memory()
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _default_orchestrator_memory()
        return data
    except Exception:
        filepath_backup = filepath + ".bak"
        try:
            if os.path.exists(filepath):
                os.replace(filepath, filepath_backup)
        except OSError:
            pass
        return _default_orchestrator_memory()


def save_orchestrator_memory(memory_data: Dict[str, Any]) -> None:
    os.makedirs(MEMORY_DIR, exist_ok=True)
    filepath = os.path.join(MEMORY_DIR, "memory_orchestrator.json")
    try:
        OrchestratorMemory.model_validate(memory_data)
    except Exception as e:
        print(f"[-] Advertencia: La memoria del orquestador no cumple el esquema de validación: {e}")

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(memory_data, f, indent=2, ensure_ascii=False)


def sanitize_gemini_text(response: Any) -> str:
    """Extrae únicamente texto legible de respuestas de Gemini descartando extras y firmas."""
    if response is None:
        return ""
    if isinstance(response, str):
        return response.strip()

    extracted_chunks: List[str] = []

    if isinstance(response, list):
        for item in response:
            if isinstance(item, str):
                if item.strip():
                    extracted_chunks.append(item.strip())
            elif isinstance(item, dict):
                if item.get("thought") is True:
                    continue
                block_type = item.get("type")
                if block_type and block_type != "text":
                    continue
                text_val = item.get("text")
                if isinstance(text_val, str) and text_val.strip():
                    extracted_chunks.append(text_val.strip())
            else:
                if getattr(item, "thought", False):
                    continue
                text_val = getattr(item, "text", None)
                if isinstance(text_val, str) and text_val.strip():
                    extracted_chunks.append(text_val.strip())
        return "\n".join(extracted_chunks).strip()

    if isinstance(response, dict):
        candidates = response.get("candidates")
        if isinstance(candidates, list):
            for cand in candidates:
                content = cand.get("content") if isinstance(cand, dict) else None
                parts = content.get("parts") if isinstance(content, dict) else None
                if isinstance(parts, list):
                    for part in parts:
                        if isinstance(part, dict) and not part.get("thought"):
                            t = part.get("text")
                            if isinstance(t, str) and t.strip():
                                extracted_chunks.append(t.strip())
            if extracted_chunks:
                return "\n".join(extracted_chunks).strip()
        if not response.get("thought") and isinstance(response.get("text"), str):
            return response["text"].strip()
        return ""

    candidates = getattr(response, "candidates", None)
    if candidates:
        for cand in candidates:
            content = getattr(cand, "content", None)
            parts = getattr(content, "parts", None) if content is not None else None
            if parts:
                for part in parts:
                    if getattr(part, "thought", False):
                        continue
                    part_text = getattr(part, "text", None)
                    if isinstance(part_text, str) and part_text.strip():
                        extracted_chunks.append(part_text.strip())
        if extracted_chunks:
            return "\n".join(extracted_chunks).strip()

    raw_text = getattr(response, "text", None)
    if isinstance(raw_text, str):
        return raw_text.strip()
    return ""


def check_destructive_guardrail(query: str) -> None:
    """Rechaza consultas con comodines masivos o comandos destructivos."""
    if query is None or not isinstance(query, str):
        raise ValueError("Consulta inválida: debe ser una cadena de texto.")
    normalized = query.strip().lower()
    if not normalized:
        raise ValueError("Consulta vacía rechazada por guardrail de seguridad.")

    forbidden_exact = {"*", "all", "in:anywhere", "in:inbox", "delete *"}
    forbidden_substrings = ("*", "in:anywhere", "in:inbox", "drop ", "delete *")

    if normalized in forbidden_exact or any(tok in normalized for tok in forbidden_substrings):
        raise ValueError(f"Consulta bloqueada por guardrail destructivo: '{query}'")


_SENSITIVE_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z_-]{16,}"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"sk-[0-9A-Za-z_-]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{20,}\b"), "[REDACTED_TELEGRAM_TOKEN]"),
    (re.compile(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})"), r"***@\2"),
    (re.compile(r"(?i)(password|passwd|secret|token|api_key)\s*[:=]\s*([^\s,;]+)"), r"\1=[REDACTED]"),
]


def _mask_sensitive_text(text: str) -> str:
    masked = text
    for pattern, replacement in _SENSITIVE_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def read_recent_logs(limit: int = 100) -> List[str]:
    """Lee las últimas líneas de execution.log enmascarando posibles credenciales o correos."""
    if limit <= 0:
        return []
    log_path = os.path.join(LOG_DIR, "execution.log")
    if not os.path.exists(log_path):
        return []
    with open(log_path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    recent = lines[-limit:]
    return [_mask_sensitive_text(line) for line in recent]
