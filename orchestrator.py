import os
import asyncio
from datetime import datetime
from typing import Dict, Any
from harness import (
    DATA_DIR,
    DOCS_DIR,
    load_state,
    save_state,
    get_file_hash,
    log_info,
    load_orchestrator_memory,
    save_orchestrator_memory,
    load_agent_memory,
)
import subagent_translator
import subagent_doc_generator
import subagent_sync_linkedin
import subagent_sync_portales


def _cv_paths() -> Dict[str, str]:
    return {
        "es": os.path.join(DATA_DIR, "cv_master_es.json"),
        "en": os.path.join(DATA_DIR, "cv_master_en.json"),
    }


def _doc_paths() -> Dict[str, str]:
    return {
        "es": os.path.join(DOCS_DIR, "HV_Fredy_Camargo_es.docx"),
        "en": os.path.join(DOCS_DIR, "HV_Fredy_Camargo_en.docx"),
    }


def get_project_status() -> Dict[str, Any]:
    """Retorna el estado consolidado del proyecto para FastAPI y Telegram."""
    state = load_state()
    orch_mem = load_orchestrator_memory()
    cv_paths = _cv_paths()
    doc_paths = _doc_paths()

    agents_memory = {}
    for agent_name in ["translator", "doc_generator", "linkedin", "portals"]:
        agents_memory[agent_name] = load_agent_memory(agent_name)

    return {
        "project_name": orch_mem.get("project_name", "CV_Fredy"),
        "overall_status": orch_mem.get("overall_status", "pending"),
        "last_sync_date": state.get("last_sync_date") or orch_mem.get("last_sync_date"),
        "cv_hashes": state.get("cv_hashes", {}),
        "portals": state.get("portals", {}),
        "files": {
            "cv_es_exists": os.path.exists(cv_paths["es"]),
            "cv_en_exists": os.path.exists(cv_paths["en"]),
            "doc_es_exists": os.path.exists(doc_paths["es"]),
            "doc_en_exists": os.path.exists(doc_paths["en"]),
        },
        "agents": {
            name: {
                "status": mem.get("status", "pending"),
                "last_execution": mem.get("last_execution"),
                "current_focus": mem.get("context", {}).get("current_focus", ""),
            }
            for name, mem in agents_memory.items()
        },
    }


def run_translation_pipeline() -> Dict[str, Any]:
    """Ejecuta la traducción ATS de ES a EN y actualiza hashes de estado."""
    cv_paths = _cv_paths()
    if not os.path.exists(cv_paths["es"]):
        return {
            "ok": False,
            "status": "error",
            "message": f"No se encontró el CV maestro en español en {cv_paths['es']}",
        }

    validated_en = subagent_translator.run_translation()
    if not validated_en:
        return {
            "ok": False,
            "status": "error",
            "message": "Fallo en la traducción ATS. Verifica GEMINI_API_KEY y los logs.",
        }

    state = load_state()
    state["cv_hashes"]["es"] = get_file_hash(cv_paths["es"])
    state["cv_hashes"]["en"] = get_file_hash(cv_paths["en"])
    state["last_sync_date"] = datetime.now().isoformat()
    save_state(state)

    return {
        "ok": True,
        "status": "success",
        "message": "Traducción ATS completada y validada con Pydantic.",
        "titulo_profesional": validated_en.titulo_profesional,
    }


def generate_all_docs() -> Dict[str, Any]:
    """Genera los documentos .docx ATS en español e inglés disponibles."""
    cv_paths = _cv_paths()
    doc_paths = _doc_paths()
    generated = []
    errors = []

    for lang in ("es", "en"):
        if os.path.exists(cv_paths[lang]):
            ok = subagent_doc_generator.generate_document_from_json(cv_paths[lang], doc_paths[lang], lang)
            if ok:
                generated.append(doc_paths[lang])
            else:
                errors.append(f"Error generando documento {lang.upper()}")
        elif lang == "es":
            errors.append(f"No se encontró {cv_paths['es']}")

    state = load_state()
    state["cv_hashes"]["es"] = get_file_hash(cv_paths["es"])
    state["cv_hashes"]["en"] = get_file_hash(cv_paths["en"])
    state["last_sync_date"] = datetime.now().isoformat()
    save_state(state)

    return {
        "ok": len(errors) == 0 and len(generated) > 0,
        "status": "success" if len(errors) == 0 else "error",
        "generated": [os.path.basename(p) for p in generated],
        "errors": errors,
        "message": "Documentos Word generados correctamente." if not errors else "; ".join(errors),
    }


async def run_portal_sync(
    portal: str,
    dry_run: bool = True,
    auto_approve: bool = False,
    interactive: bool = False,
    lang: str = "es",
) -> Dict[str, Any]:
    """Orquesta la sincronización de un portal específico de forma segura para API/Telegram."""
    normalized_portal = portal.strip().lower()
    if normalized_portal == "linkedin":
        return await subagent_sync_linkedin.sync_linkedin_profile(
            lang=lang,
            interactive=interactive,
            auto_approve=auto_approve,
            dry_run=dry_run,
        )
    if normalized_portal == "indeed":
        return await subagent_sync_portales.sync_indeed_portal(
            lang=lang,
            interactive=interactive,
            auto_approve=auto_approve,
            dry_run=dry_run,
        )
    return {
        "ok": False,
        "portal": normalized_portal,
        "status": "error",
        "dry_run": dry_run,
        "message": f"Portal no soportado: {portal}",
    }


async def run_orchestrator():
    log_info("=== Iniciando Orquestador de Sincronización de CV ===")
    cv_paths = _cv_paths()
    doc_paths = _doc_paths()

    orch_mem = load_orchestrator_memory()
    orch_mem["execution_history"].append({
        "timestamp": datetime.now().isoformat(),
        "event": "Inicio de ejecución del Orquestador",
    })
    save_orchestrator_memory(orch_mem)

    if not os.path.exists(cv_paths["es"]):
        print(f"[-] Error crítico: No se encontró el CV maestro en español en {cv_paths['es']}")
        orch_mem["overall_status"] = "error"
        orch_mem["execution_history"].append({
            "timestamp": datetime.now().isoformat(),
            "event": "Fallo crítico: No se encontró cv_master_es.json",
        })
        save_orchestrator_memory(orch_mem)
        return

    state = load_state()
    current_hash_es = get_file_hash(cv_paths["es"])
    last_hash_es = state["cv_hashes"].get("es", "")
    has_changes = False

    if current_hash_es != last_hash_es:
        log_info("Se detectaron cambios en el CV maestro en español. Iniciando actualización...")
        has_changes = True

        trans_res = run_translation_pipeline()
        if not trans_res["ok"]:
            log_info("Fallo en la traducción. Abortando flujo de sincronización para evitar inconsistencias.")
            orch_mem["overall_status"] = "error"
            orch_mem["execution_history"].append({
                "timestamp": datetime.now().isoformat(),
                "event": "Fallo en traducción con subagent_translator.py",
            })
            save_orchestrator_memory(orch_mem)
            return

        log_info("Compilando documentos físicos de Word...")
        subagent_doc_generator.generate_document_from_json(cv_paths["es"], doc_paths["es"], "es")
        subagent_doc_generator.generate_document_from_json(cv_paths["en"], doc_paths["en"], "en")

        state = load_state()
        for portal in state["portals"]:
            state["portals"][portal]["status"] = "pending"
        save_state(state)

        orch_mem["execution_history"].append({
            "timestamp": datetime.now().isoformat(),
            "event": "Cambios locales procesados: Traducción y generación de documentos Word completadas.",
        })
        save_orchestrator_memory(orch_mem)
    else:
        log_info("No se detectaron cambios locales en cv_master_es.json.")

    state = load_state()
    auto_approve_env = os.environ.get("AUTO_APPROVE") == "True"

    for portal, info in state["portals"].items():
        status = info.get("status", "pending")
        if status in ("pending", "error") or has_changes:
            print(f"\n[?] El portal '{portal}' está en estado '{status}'.")
            if auto_approve_env:
                print(f"¿Desea iniciar la sincronización para '{portal}' ahora? (y/n): y [AUTO-APPROVED]")
                user_input = "y"
            else:
                print(f"¿Desea iniciar la sincronización para '{portal}' ahora? (y/n): ", end="")
                user_input = input()

            if user_input.strip().lower() in ("y", "yes"):
                log_info(f"Iniciando sincronización para el portal: {portal}...")
                res = await run_portal_sync(
                    portal=portal,
                    dry_run=False,
                    auto_approve=auto_approve_env,
                    interactive=True,
                    lang="es",
                )
                event_msg = (
                    f"Sincronización exitosa en {portal}"
                    if res.get("ok")
                    else f"Error en sincronización de {portal}: {res.get('message')}"
                )
                orch_mem["execution_history"].append({
                    "timestamp": datetime.now().isoformat(),
                    "event": event_msg,
                })
                save_orchestrator_memory(orch_mem)
            else:
                log_info(f"Sincronización para '{portal}' postergada por el usuario.")
                orch_mem["execution_history"].append({
                    "timestamp": datetime.now().isoformat(),
                    "event": f"Sincronización de portal '{portal}' postergada por el usuario",
                })
                save_orchestrator_memory(orch_mem)

    orch_mem = load_orchestrator_memory()
    for agent_name in ["translator", "doc_generator", "linkedin", "portals"]:
        agent_mem = load_agent_memory(agent_name)
        orch_mem["project_context"]["agents_context_summary"][agent_name] = {
            "status": agent_mem.get("status", "pending"),
            "last_execution": agent_mem.get("last_execution"),
            "current_focus": agent_mem.get("context", {}).get("current_focus", ""),
        }

    orch_mem["last_sync_date"] = datetime.now().isoformat()
    orch_mem["overall_status"] = "success"
    orch_mem["execution_history"].append({
        "timestamp": datetime.now().isoformat(),
        "event": "Proceso de orquestación finalizado con éxito",
    })
    save_orchestrator_memory(orch_mem)
    log_info("=== Proceso de Orquestación Finalizado ===")


if __name__ == "__main__":
    asyncio.run(run_orchestrator())
