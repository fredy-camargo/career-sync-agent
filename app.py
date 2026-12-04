import asyncio
import inspect
import json
import os
import tempfile
from typing import Any, Dict, Optional

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

import harness
from harness import BASE_DIR, check_destructive_guardrail, load_env, load_state, read_recent_logs
from models import CVMaster, SyncRequest
from orchestrator import (
    generate_all_docs,
    get_project_status,
    run_portal_sync,
    run_translation_pipeline,
)
from subagent_translator import audit_cv_profile

try:
    from security_scan import run_security_scan
except ImportError:
    run_security_scan = None

load_env()

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(APP_ROOT, "static")
_INITIAL_BASE_DIR = BASE_DIR
_INITIAL_DATA_DIR = getattr(harness, "DATA_DIR", os.path.join(BASE_DIR, "data"))
_INITIAL_DOCS_DIR = getattr(harness, "DOCS_DIR", os.path.join(BASE_DIR, "docs"))

ALLOWED_LANGS = {"es", "en"}
CV_FILE_ALLOWLIST = {
    "es": "cv_master_es.json",
    "en": "cv_master_en.json",
}
DOC_FILE_ALLOWLIST = {
    "es": "HV_Fredy_Camargo_es.docx",
    "en": "HV_Fredy_Camargo_en.docx",
}
ALLOWED_PORTALS = {"linkedin", "indeed"}

CSP_POLICY = (
    "default-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "img-src 'self' data:;"
)


class AuditRequest(BaseModel):
    lang: str = "es"
    query: Optional[str] = None


def _get_base_dir() -> str:
    """Resuelve el directorio base respetando overrides en pruebas."""
    if BASE_DIR != _INITIAL_BASE_DIR:
        return BASE_DIR
    return getattr(harness, "BASE_DIR", BASE_DIR)


def _get_data_dir() -> str:
    """Resuelve el directorio de datos respetando monkeypatches en pruebas."""
    if BASE_DIR != _INITIAL_BASE_DIR:
        return os.path.join(BASE_DIR, "data")
    current_data = getattr(harness, "DATA_DIR", _INITIAL_DATA_DIR)
    if current_data != _INITIAL_DATA_DIR:
        return current_data
    return os.path.join(_get_base_dir(), "data")


def _get_docs_dir() -> str:
    """Resuelve el directorio de documentos respetando monkeypatches en pruebas."""
    if BASE_DIR != _INITIAL_BASE_DIR:
        return os.path.join(BASE_DIR, "docs")
    current_docs = getattr(harness, "DOCS_DIR", _INITIAL_DOCS_DIR)
    if current_docs != _INITIAL_DOCS_DIR:
        return current_docs
    return os.path.join(_get_base_dir(), "docs")


async def _call_maybe_async(func: Any, *args: Any, **kwargs: Any) -> Any:
    """Ejecuta funciones síncronas o asíncronas sin bloquear el event loop."""
    if inspect.iscoroutinefunction(func):
        return await func(*args, **kwargs)
    result = await asyncio.to_thread(func, *args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


app = FastAPI(
    title="Career Sync Agent",
    description="Interfaz local Zero-Trust para gestión ATS, documentos Word y sincronización de portales.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8010",
        "http://localhost:8010",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next: Any):
    """Agrega cabeceras de seguridad Zero-Trust en todas las respuestas."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = CSP_POLICY
    return response


if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def serve_index():
    """Sirve la interfaz web principal."""
    index_path = os.path.join(STATIC_DIR, "index.html")
    if not os.path.isfile(index_path):
        raise HTTPException(status_code=404, detail="Interfaz web no encontrada.")
    return FileResponse(index_path)


@app.get("/api/health")
async def health_check() -> Dict[str, str]:
    """Comprueba que el servidor local está activo."""
    return {"status": "ok", "craft": "FC-AGY-01"}


@app.get("/api/status")
async def get_status() -> Dict[str, Any]:
    """Retorna el estado del proyecto, portales, hashes y banderas de configuración sin exponer secretos."""
    base_dir = _get_base_dir()
    project_status = await _call_maybe_async(get_project_status)
    if not isinstance(project_status, dict):
        project_status = load_state()

    docs_status: Dict[str, Dict[str, Any]] = {}
    docs_dir = _get_docs_dir()
    for lang, filename in DOC_FILE_ALLOWLIST.items():
        fpath = os.path.join(docs_dir, filename)
        exists = os.path.isfile(fpath)
        docs_status[lang] = {
            "filename": filename,
            "exists": exists,
            "size_bytes": os.path.getsize(fpath) if exists else 0,
        }

    result = dict(project_status)
    result["docs"] = docs_status
    result["integrations"] = {
        "telegram_bot_token_configured": bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()),
        "telegram_allowed_user_id_configured": bool(os.environ.get("TELEGRAM_ALLOWED_USER_ID", "").strip()),
        "gemini_api_key_configured": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
    }
    return result


@app.get("/api/cv/{lang}")
async def get_cv(lang: str) -> Dict[str, Any]:
    """Lee y retorna el CV maestro en español ('es') o inglés ('en')."""
    if lang not in ALLOWED_LANGS:
        raise HTTPException(
            status_code=400,
            detail="Idioma inválido. Solo se permite 'es' o 'en'.",
        )
    cv_path = os.path.join(_get_data_dir(), CV_FILE_ALLOWLIST[lang])
    if not os.path.isfile(cv_path):
        raise HTTPException(
            status_code=404,
            detail=f"No se encontró el archivo del CV para el idioma '{lang}'.",
        )
    try:
        with open(cv_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"El archivo CV ({lang}) tiene un formato JSON inválido: {exc}",
        ) from exc


@app.put("/api/cv/{lang}")
async def update_cv(lang: str, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Valida con CVMaster y guarda atómicamente el CV maestro."""
    if lang not in ALLOWED_LANGS:
        raise HTTPException(
            status_code=400,
            detail="Idioma inválido. Solo se permite 'es' o 'en'.",
        )
    try:
        validated = CVMaster.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Datos del CV inválidos según el esquema CVMaster: {exc.errors()}",
        ) from exc

    data_dir = _get_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    target_path = os.path.join(data_dir, CV_FILE_ALLOWLIST[lang])

    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=data_dir,
            prefix=f".tmp_cv_{lang}_",
            suffix=".json",
            delete=False,
        ) as tmp_file:
            tmp_path = tmp_file.name
            json.dump(validated.model_dump(), tmp_file, indent=2, ensure_ascii=False)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, target_path)
        tmp_path = None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    return {
        "status": "ok",
        "message": f"CV en '{lang.upper()}' validado y guardado correctamente.",
        "cv": validated.model_dump(),
    }


@app.post("/api/actions/translate")
async def action_translate() -> Dict[str, Any]:
    """Ejecuta el pipeline de traducción y optimización ATS."""
    result = await _call_maybe_async(run_translation_pipeline)
    if result is None or (isinstance(result, dict) and result.get("status") == "error"):
        msg = result.get("message") if isinstance(result, dict) else "No se pudo completar la traducción. Verifica GEMINI_API_KEY y los logs."
        raise HTTPException(status_code=500, detail=msg)
    serialized = result.model_dump() if hasattr(result, "model_dump") else result
    return {
        "status": "ok",
        "message": "Traducción al inglés y optimización ATS completadas.",
        "result": serialized,
    }


@app.post("/api/actions/generate-docs")
async def action_generate_docs() -> Dict[str, Any]:
    """Genera los documentos Word (.docx) en español e inglés."""
    result = await _call_maybe_async(generate_all_docs)
    return {
        "status": "ok",
        "message": "Documentos Word generados correctamente.",
        "result": result,
    }


@app.get("/api/docs/{lang}/download")
async def download_doc(lang: str):
    """Descarga el documento Word permitido por allowlist estricta sin path traversal."""
    if lang not in DOC_FILE_ALLOWLIST:
        raise HTTPException(
            status_code=400,
            detail="Idioma de documento inválido. Solo se permite 'es' o 'en'.",
        )
    docs_dir = os.path.realpath(_get_docs_dir())
    filename = DOC_FILE_ALLOWLIST[lang]
    file_path = os.path.realpath(os.path.join(docs_dir, filename))

    if not file_path.startswith(docs_dir + os.sep):
        raise HTTPException(status_code=400, detail="Ruta de documento no permitida.")

    if not os.path.isfile(file_path):
        raise HTTPException(
            status_code=404,
            detail=f"El documento '{filename}' aún no existe. Genéralo primero.",
        )

    return FileResponse(
        path=file_path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=filename,
    )


@app.get("/api/diff")
async def get_diff() -> Dict[str, Any]:
    """Retorna el contenido de diff_proposed.json si existe."""
    base_dir = _get_base_dir()
    diff_path = os.path.join(base_dir, "diff_proposed.json")
    if not os.path.isfile(diff_path):
        return {
            "exists": False,
            "diff": None,
            "message": "No hay cambios propuestos pendientes.",
        }
    try:
        with open(diff_path, "r", encoding="utf-8") as f:
            diff_data = json.load(f)
        return {"exists": True, "diff": diff_data}
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Error al leer diff_proposed.json: {exc}",
        ) from exc


@app.post("/api/actions/sync/{portal}")
async def action_sync_portal(
    portal: str,
    req: Optional[SyncRequest] = Body(default=None),
) -> Dict[str, Any]:
    """Ejecuta sincronización dry-run o real con confirmación explícita Human-in-the-Loop."""
    if portal not in ALLOWED_PORTALS:
        raise HTTPException(
            status_code=400,
            detail="Portal inválido. Solo se permite 'linkedin' o 'indeed'.",
        )
    sync_req = req if req is not None else SyncRequest()

    if not sync_req.dry_run and not sync_req.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirmación explícita requerida (Human-in-the-Loop): para aplicar cambios reales debes establecer confirm=true.",
        )

    result = await _call_maybe_async(
        run_portal_sync,
        portal,
        dry_run=sync_req.dry_run,
        auto_approve=sync_req.confirm,
        interactive=False,
    )
    return {
        "status": "ok",
        "portal": portal,
        "dry_run": sync_req.dry_run,
        "message": (
            f"Previsualización (dry-run) completada para {portal}."
            if sync_req.dry_run
            else f"Sincronización ejecutada para {portal}."
        ),
        "result": result,
    }


@app.post("/api/actions/audit")
async def action_audit(req: Optional[AuditRequest] = Body(default=None), lang: str = "es") -> Dict[str, Any]:
    """Ejecuta la auditoría ATS sobre el perfil maestro."""
    target_lang = req.lang if req is not None else lang
    if target_lang not in ALLOWED_LANGS:
        raise HTTPException(
            status_code=400,
            detail="Idioma inválido para auditoría. Solo se permite 'es' o 'en'.",
        )
    if req is not None and req.query:
        try:
            check_destructive_guardrail(req.query)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    audit_result = await _call_maybe_async(audit_cv_profile, target_lang)
    return {
        "status": "ok",
        "lang": target_lang,
        "audit": audit_result,
    }


@app.post("/api/security/scan")
async def action_security_scan() -> Dict[str, Any]:
    """Ejecuta el escaneo de seguridad OWASP 2025 del proyecto."""
    scanner = run_security_scan
    if scanner is None:
        try:
            from security_scan import run_security_scan as imported_scanner
            scanner = imported_scanner
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail="El módulo security_scan.py aún no está disponible.",
            ) from exc

    base_dir = _get_base_dir()
    sig = inspect.signature(scanner)
    if len(sig.parameters) >= 1:
        scan_result = await _call_maybe_async(scanner, base_dir)
    else:
        scan_result = await _call_maybe_async(scanner)
    return {
        "status": "ok",
        "scan": scan_result,
    }


@app.get("/api/logs")
async def get_logs() -> Dict[str, Any]:
    """Retorna las últimas 100 líneas de ejecución enmascaradas."""
    logs = await _call_maybe_async(read_recent_logs, 100)
    return {"logs": logs}


if __name__ == "__main__":
    uvicorn.run("app:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8010")))
