import os
import json
import asyncio
from datetime import datetime
from typing import Dict, Any
from playwright.async_api import async_playwright
from harness import (
    BASE_DIR,
    CONFIG_DIR,
    DOCS_DIR,
    load_env,
    log_failure,
    log_info,
    update_portal_state,
    get_file_hash,
    load_agent_memory,
    save_agent_memory,
)

load_env()

PORTALS_CONFIG_FILE = os.path.join(CONFIG_DIR, "portals_config.json")
DIFF_FILE = os.path.join(BASE_DIR, "diff_proposed.json")


async def check_captcha(page, portal_config: Dict[str, Any], interactive: bool = True) -> bool:
    """Detecta retos de CAPTCHA/Cloudflare en Indeed sin intentar evadirlos."""
    current_url = page.url.lower()
    is_challenge = any(tok in current_url for tok in ("challenge", "captcha", "cloudflare", "checkpoint"))

    captcha_selector = portal_config.get("selectors", {}).get("captcha_challenge")
    if not is_challenge and captcha_selector:
        try:
            is_challenge = await page.locator(captcha_selector).first.is_visible(timeout=1000)
        except Exception:
            pass

    if is_challenge:
        if not interactive:
            log_info("[!] Reto CAPTCHA/Cloudflare detectado en Indeed en modo no interactivo.")
            return True

        print("\n[!] ALERTA: Reto de seguridad (CAPTCHA/Cloudflare) detectado en Indeed/Portal.")
        print("[!] Resuelva el desafío manualmente en la ventana del navegador.")
        print("[!] Presione ENTER aquí una vez superado y estando dentro de la cuenta...")
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, input)
        return True
    return False


async def sync_indeed_portal(
    lang: str = "es",
    interactive: bool = True,
    auto_approve: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    mem = load_agent_memory("portals")
    mem["status"] = "running"
    mem["last_execution"] = datetime.now().isoformat()
    save_agent_memory("portals", mem)

    doc_path = os.path.join(DOCS_DIR, f"HV_Fredy_Camargo_{lang}.docx")
    if not os.path.exists(doc_path):
        fallback = os.path.join(DOCS_DIR, "HV_Fredy_Camargo.docx") if lang == "es" else None
        doc_path = fallback if fallback and os.path.exists(fallback) else doc_path

    if not doc_path or not os.path.exists(doc_path):
        msg = f"Documento de hoja de vida '{doc_path}' no existe para sincronizar."
        print(f"[-] Error: {msg}")
        mem["status"] = "error"
        mem["context"]["known_issues"] = list(set(mem["context"]["known_issues"] + [msg]))
        save_agent_memory("portals", mem)
        return {"ok": False, "portal": "indeed", "status": "error", "dry_run": dry_run, "message": msg, "diff": None}

    file_hash = get_file_hash(doc_path)
    diff = {
        "timestamp": datetime.now().isoformat(),
        "portal": "indeed",
        "changes": [
            {
                "section": "resume_file",
                "action": "upload",
                "file_path": doc_path,
                "file_hash": file_hash,
                "description": f"Subir la hoja de vida física actualizada: {os.path.basename(doc_path)}",
            }
        ],
    }

    if dry_run:
        with open(DIFF_FILE, "w", encoding="utf-8") as f:
            json.dump(diff, f, indent=2, ensure_ascii=False)
        mem["status"] = "success"
        save_agent_memory("portals", mem)
        return {
            "ok": True,
            "portal": "indeed",
            "status": "preview",
            "dry_run": True,
            "diff": diff,
            "changes_count": len(diff["changes"]),
            "message": f"Vista previa Indeed: se subiría {os.path.basename(doc_path)} sin modificar la web.",
        }

    with open(PORTALS_CONFIG_FILE, "r", encoding="utf-8") as f:
        indeed_config = json.load(f)["indeed"]

    log_info("Iniciando Playwright para sincronización de Indeed...")
    user_data_dir = os.path.join(CONFIG_DIR, "user_data_indeed")

    async with async_playwright() as p:
        headless = os.environ.get("PLAYWRIGHT_HEADLESS", "False").lower() in ("true", "1")
        if not interactive and "PLAYWRIGHT_HEADLESS" not in os.environ:
            headless = True
        slow_mo = int(os.environ.get("PLAYWRIGHT_SLOW_MO", "1500"))

        context = await p.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            headless=headless,
            slow_mo=slow_mo,
            viewport={"width": 1280, "height": 720},
        )
        page = await context.new_page()

        try:
            log_info("Navegando a Indeed Profile...")
            await page.goto("https://profile.indeed.com/")
            await asyncio.sleep(3)

            if await check_captcha(page, indeed_config, interactive=interactive) and not interactive:
                msg = "Indeed presentó un reto CAPTCHA/Cloudflare. Resuélvelo manualmente antes de continuar."
                update_portal_state("indeed", "captcha_required", error=msg)
                return {"ok": False, "portal": "indeed", "status": "captcha_required", "dry_run": False, "message": msg, "diff": diff}

            email_input = page.locator(indeed_config["selectors"]["username_input"])
            is_logged_in = not (await email_input.first.is_visible(timeout=3000))

            if not is_logged_in:
                log_info("Se requiere iniciar sesión en Indeed...")
                username = os.environ.get("INDEED_USERNAME")
                password = os.environ.get("INDEED_PASSWORD")

                if username and password:
                    await email_input.first.fill(username)
                    submit_email_btn = page.locator("button[type='submit'], button#login-submit-button, button:has-text('Continuar')")
                    await submit_email_btn.first.click()
                    await asyncio.sleep(3)

                    if await check_captcha(page, indeed_config, interactive=interactive) and not interactive:
                        msg = "Indeed solicitó CAPTCHA/Cloudflare durante el inicio de sesión."
                        update_portal_state("indeed", "captcha_required", error=msg)
                        return {"ok": False, "portal": "indeed", "status": "captcha_required", "dry_run": False, "message": msg, "diff": diff}

                    pass_input = page.locator(indeed_config["selectors"]["password_input"])
                    if await pass_input.first.is_visible(timeout=3000):
                        await pass_input.first.fill(password)
                        submit_pass_btn = page.locator(indeed_config["selectors"]["login_btn"])
                        await submit_pass_btn.first.click()
                        await asyncio.sleep(4)

                    if await check_captcha(page, indeed_config, interactive=interactive) and not interactive:
                        msg = "Indeed solicitó CAPTCHA/Cloudflare tras ingresar credenciales."
                        update_portal_state("indeed", "captcha_required", error=msg)
                        return {"ok": False, "portal": "indeed", "status": "captcha_required", "dry_run": False, "message": msg, "diff": diff}
                elif interactive:
                    print("[-] ADVERTENCIA: Credenciales de Indeed no especificadas en .env.")
                    print("[!] Inicie sesión manualmente en la ventana abierta de Playwright.")
                    print("[!] Una vez logueado, presione ENTER aquí...")
                    loop = asyncio.get_running_loop()
                    await loop.run_in_executor(None, input)
                else:
                    msg = "No hay sesión activa en Indeed y el modo es no interactivo."
                    update_portal_state("indeed", "login_required", error=msg)
                    return {"ok": False, "portal": "indeed", "status": "login_required", "dry_run": False, "message": msg, "diff": diff}

            await page.goto("https://profile.indeed.com/")
            await asyncio.sleep(3)

            with open(DIFF_FILE, "w", encoding="utf-8") as f:
                json.dump(diff, f, indent=2, ensure_ascii=False)

            effective_approve = auto_approve or os.environ.get("AUTO_APPROVE") == "True"
            if not effective_approve:
                if not interactive:
                    update_portal_state("indeed", "pending")
                    return {
                        "ok": True,
                        "portal": "indeed",
                        "status": "pending",
                        "dry_run": False,
                        "diff": diff,
                        "changes_count": 1,
                        "message": "Se requiere confirmación explícita para subir el CV a Indeed.",
                    }
                print("¿Desea proceder con la carga del archivo en Indeed? (y/n): ", end="")
                loop = asyncio.get_running_loop()
                user_approval = await loop.run_in_executor(None, input)
                if user_approval.strip().lower() not in ("y", "yes"):
                    update_portal_state("indeed", "pending")
                    mem["status"] = "pending"
                    save_agent_memory("portals", mem)
                    return {
                        "ok": False,
                        "portal": "indeed",
                        "status": "pending",
                        "dry_run": False,
                        "diff": diff,
                        "changes_count": 1,
                        "message": "Carga en Indeed cancelada por el usuario.",
                    }

            log_info("Subiendo archivo currículum a Indeed...")
            file_input = page.locator(indeed_config["selectors"]["resume_upload_input"])
            if not await file_input.is_visible():
                replace_btn = page.locator("button:has-text('Reemplazar'), button:has-text('Subir currículum')")
                if await replace_btn.is_visible():
                    await replace_btn.click()
                    await asyncio.sleep(1)

            await page.set_input_files(indeed_config["selectors"]["resume_upload_input"], doc_path)
            await asyncio.sleep(5)

            log_info("Sincronización de Indeed finalizada con éxito.")
            update_portal_state("indeed", "synchronized")
            mem["status"] = "success"
            mem["context"]["optimizations_made"] = list(set(mem["context"]["optimizations_made"] + [
                f"Carga del archivo de CV actualizado: {os.path.basename(doc_path)} en Indeed.",
            ]))
            mem["context"]["pending_improvements"] = []
            save_agent_memory("portals", mem)
            return {
                "ok": True,
                "portal": "indeed",
                "status": "synchronized",
                "dry_run": False,
                "diff": diff,
                "changes_count": 1,
                "message": f"Archivo {os.path.basename(doc_path)} cargado exitosamente en Indeed.",
            }

        except Exception as e:
            await log_failure("indeed", str(e), page)
            mem["status"] = "error"
            mem["context"]["known_issues"] = list(set(mem["context"]["known_issues"] + [str(e)]))
            save_agent_memory("portals", mem)
            return {
                "ok": False,
                "portal": "indeed",
                "status": "error",
                "dry_run": False,
                "diff": diff,
                "changes_count": 0,
                "message": str(e),
            }
        finally:
            await context.close()


if __name__ == "__main__":
    asyncio.run(sync_indeed_portal("es"))
