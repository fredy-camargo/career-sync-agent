import os
import json
import asyncio
from datetime import datetime
from typing import Dict, Any
from playwright.async_api import async_playwright
from models import CVMaster
from harness import (
    BASE_DIR,
    CONFIG_DIR,
    DATA_DIR,
    load_env,
    log_failure,
    log_info,
    update_portal_state,
    load_agent_memory,
    save_agent_memory,
)

load_env()

PORTALS_CONFIG_FILE = os.path.join(CONFIG_DIR, "portals_config.json")
SKILLS_MAPPING_FILE = os.path.join(CONFIG_DIR, "skills_mapping.json")
DIFF_FILE = os.path.join(BASE_DIR, "diff_proposed.json")


async def check_captcha(page, portal_config: Dict[str, Any], interactive: bool = True) -> bool:
    """Detecta retos de CAPTCHA/2FA en LinkedIn sin evadirlos."""
    current_url = page.url.lower()
    is_challenge = "checkpoint" in current_url or "challenge" in current_url or "captcha" in current_url

    selectors = portal_config.get("selectors", {})
    captcha_selector = selectors.get("captcha_challenge")

    if not is_challenge and captcha_selector:
        try:
            is_challenge = await page.locator(captcha_selector).first.is_visible(timeout=1000)
        except Exception:
            pass

    if not is_challenge:
        try:
            header_match = await page.locator(
                "h1:has-text('verification'), h1:has-text('verificación'), "
                "h2:has-text('verification'), h2:has-text('verificación'), "
                "h1:has-text('quick verification'), h2:has-text('quick verification'), "
                "h1:has-text('security check'), h1:has-text('comprobación de seguridad')"
            ).first.is_visible(timeout=1000)
            input_match = await page.locator(
                "input[id*='code'], input[id*='pin'], input[name*='pin'], input[name*='code']"
            ).first.is_visible(timeout=1000)
            is_challenge = header_match or input_match
        except Exception:
            pass

    if is_challenge:
        if not interactive:
            log_info("[!] Reto de seguridad (CAPTCHA/2FA) detectado en modo no interactivo.")
            return True

        print("\n[!] ALERTA: Reto de seguridad (CAPTCHA o código de verificación por correo) detectado.")
        print("[!] El navegador se encuentra pausado interactivamente.")
        print("[!] Por favor, resuelva el CAPTCHA o ingrese el código directamente en la ventana de Playwright.")
        print("[!] Una vez completado el reto y estando en la pantalla principal, presione ENTER para continuar...")

        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, input)
        print("[+] Reanudando automatización...")
        return True
    return False


async def dismiss_promotional_popups(page) -> None:
    try:
        dialogs = await page.locator("dialog[open]").all()
        for dialog in dialogs:
            header_text = ""
            try:
                header = dialog.locator("#dialog-header, h2").first
                if await header.is_visible(timeout=500):
                    header_text = await header.inner_text()
            except Exception:
                pass

            dialog_text = await dialog.inner_text()
            is_edit_dialog = any(
                x in header_text.lower()
                for x in ["editar", "añadir", "add", "edit", "presentación", "acerca de", "aptitud", "skill", "contacto", "contact"]
            )
            is_promo = any(
                x in dialog_text.lower()
                for x in ["premium", "conversaciones exclusivas", "probar gratis", "try premium"]
            )

            if is_promo or (not is_edit_dialog and header_text == ""):
                log_info(f"[!] Detectado modal promocional ('{header_text}'). Cerrando...")
                close_btn = dialog.locator(
                    "button[aria-label*='Descartar'], button[aria-label*='Cerrar'], "
                    "button[aria-label*='Dismiss'], button[aria-label*='Close'], button:has(svg[id*='close'])"
                ).first
                if await close_btn.is_visible(timeout=1000):
                    await close_btn.click(force=True)
                    await asyncio.sleep(1.5)
                else:
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(1.5)
    except Exception:
        pass


async def get_linkedin_profile_data(page, cv_master: CVMaster = None) -> Dict[str, Any]:
    log_info("Leyendo perfil actual de LinkedIn para extraer información actual...")

    headline = cv_master.titulo_profesional if cv_master else "Profesional en Finanzas y Negocios Internacionales"
    try:
        headline_el = page.locator(
            "h2.text-body-medium, div.text-body-medium, [data-generated-suggestion-target='headline']"
        ).first
        if await headline_el.is_visible(timeout=3000):
            headline = (await headline_el.inner_text()).strip()
            log_info(f"Titular actual detectado en LinkedIn: '{headline}'")
    except Exception as e:
        log_info(f"No se pudo extraer el titular actual: {e}. Usando fallback.")

    resumen = cv_master.resumen if cv_master else ""
    try:
        about_section = page.locator("section:has(#about-card), section:has-text('Acerca de'), section:has-text('About')").first
        if await about_section.is_visible(timeout=3000):
            text_el = about_section.locator("span.aria-hidden, div.inline-show-more-text").first
            if await text_el.is_visible():
                resumen = (await text_el.inner_text()).strip()
                log_info("Extracto 'Acerca de' actual extraído de LinkedIn con éxito.")
    except Exception as e:
        log_info(f"No se pudo extraer el resumen actual: {e}. Usando fallback.")

    return {
        "titulo_profesional": headline,
        "resumen": resumen,
        "skills": ["SQL", "Excel", "VBA"],
    }


def generate_diff(current_web_data: Dict[str, Any], local_cv: CVMaster) -> Dict[str, Any]:
    diff: Dict[str, Any] = {
        "timestamp": datetime.now().isoformat(),
        "portal": "linkedin",
        "changes": [],
    }

    if current_web_data.get("titulo_profesional") != local_cv.titulo_profesional:
        diff["changes"].append({
            "section": "titulo_profesional",
            "action": "update",
            "current": current_web_data.get("titulo_profesional", ""),
            "proposed": local_cv.titulo_profesional,
        })

    if current_web_data.get("resumen") != local_cv.resumen:
        diff["changes"].append({
            "section": "resumen",
            "action": "update",
            "current": current_web_data.get("resumen", ""),
            "proposed": local_cv.resumen,
        })

    current_skills_set = set(current_web_data.get("skills", []))
    local_skills = []
    for cat in local_cv.skills:
        local_skills.extend(cat.habilidades)

    skills_to_add = [s for s in local_skills if s not in current_skills_set]
    if skills_to_add:
        diff["changes"].append({
            "section": "skills",
            "action": "add",
            "proposed": skills_to_add,
        })

    if local_cv.contacto.github:
        diff["changes"].append({
            "section": "github",
            "action": "ensure_link",
            "proposed": local_cv.contacto.github,
        })

    return diff


def _build_local_linkedin_preview_diff(cv: CVMaster) -> Dict[str, Any]:
    baseline = {
        "titulo_profesional": "(Perfil web actual - pendiente lectura en vivo)",
        "resumen": "(Extracto web actual - pendiente lectura en vivo)",
        "skills": [],
    }
    diff = generate_diff(baseline, cv)
    diff["mode"] = "dry_run_local_preview"
    return diff


async def sync_linkedin_profile(
    lang: str = "es",
    interactive: bool = True,
    auto_approve: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    mem = load_agent_memory("linkedin")
    mem["status"] = "running"
    mem["last_execution"] = datetime.now().isoformat()
    save_agent_memory("linkedin", mem)

    cv_path = os.path.join(DATA_DIR, f"cv_master_{lang}.json")
    if not os.path.exists(cv_path):
        msg = f"Archivo de CV '{cv_path}' no existe."
        print(f"[-] Error: {msg}")
        mem["status"] = "error"
        mem["context"]["known_issues"] = list(set(mem["context"]["known_issues"] + [msg]))
        save_agent_memory("linkedin", mem)
        return {"ok": False, "portal": "linkedin", "status": "error", "dry_run": dry_run, "message": msg, "diff": None}

    with open(cv_path, "r", encoding="utf-8") as f:
        cv = CVMaster.model_validate(json.load(f))

    # Modo dry_run: retorna el diff sin tocar la web
    if dry_run:
        diff = _build_local_linkedin_preview_diff(cv)
        with open(DIFF_FILE, "w", encoding="utf-8") as f:
            json.dump(diff, f, indent=2, ensure_ascii=False)
        mem["status"] = "success"
        save_agent_memory("linkedin", mem)
        return {
            "ok": True,
            "portal": "linkedin",
            "status": "preview",
            "dry_run": True,
            "diff": diff,
            "changes_count": len(diff.get("changes", [])),
            "message": "Vista previa generada localmente sin modificar LinkedIn.",
        }

    with open(PORTALS_CONFIG_FILE, "r", encoding="utf-8") as f:
        linkedin_config = json.load(f)["linkedin"]

    skills_map = {}
    if os.path.exists(SKILLS_MAPPING_FILE):
        with open(SKILLS_MAPPING_FILE, "r", encoding="utf-8") as f:
            skills_map = json.load(f)

    log_info("Iniciando Playwright para sincronización de LinkedIn...")
    user_data_dir = os.path.join(CONFIG_DIR, "user_data_linkedin")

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
            log_info("Navegando a LinkedIn...")
            await page.goto(linkedin_config["url"])
            await asyncio.sleep(2)

            if await check_captcha(page, linkedin_config, interactive=interactive) and not interactive:
                msg = "LinkedIn presentó un reto CAPTCHA/2FA. Resuélvelo manualmente antes de continuar."
                update_portal_state("linkedin", "captcha_required", error=msg)
                return {"ok": False, "portal": "linkedin", "status": "captcha_required", "dry_run": False, "message": msg, "diff": None}

            is_logged_in = await page.locator(
                "button:has-text('Yo'):visible, button[aria-label*='Yo']:visible, "
                "button:has-text('Me'):visible, button[aria-label*='Me']:visible, "
                "a[href*='/feed/']:visible, #global-nav:visible"
            ).first.is_visible(timeout=3000)

            if not is_logged_in:
                log_info("No se detectó sesión activa. Navegando al login de LinkedIn...")
                await page.goto(linkedin_config["login_url"])

                username = os.environ.get("LINKEDIN_USERNAME")
                password = os.environ.get("LINKEDIN_PASSWORD")

                if username and password:
                    log_info("Ingresando credenciales...")
                    await page.fill(linkedin_config["selectors"]["username_input"], username)
                    await page.fill(linkedin_config["selectors"]["password_input"], password)
                    await page.click(linkedin_config["selectors"]["login_btn"])
                    await asyncio.sleep(3)

                    if await check_captcha(page, linkedin_config, interactive=interactive) and not interactive:
                        msg = "LinkedIn solicitó verificación CAPTCHA/2FA tras el login."
                        update_portal_state("linkedin", "captcha_required", error=msg)
                        return {"ok": False, "portal": "linkedin", "status": "captcha_required", "dry_run": False, "message": msg, "diff": None}
                elif interactive:
                    print("[-] ADVERTENCIA: Credenciales no especificadas en .env.")
                    print("[!] Por favor, inicie sesión manualmente en la ventana de Playwright.")
                    print("[!] Una vez logueado y posicionado en la pantalla de inicio, presione ENTER aquí...")
                    loop = asyncio.get_running_loop()
                    await loop.run_in_executor(None, input)
                else:
                    msg = "No hay sesión activa en LinkedIn y el modo es no interactivo."
                    update_portal_state("linkedin", "login_required", error=msg)
                    return {"ok": False, "portal": "linkedin", "status": "login_required", "dry_run": False, "message": msg, "diff": None}

            log_info("Navegando al perfil del usuario...")
            await page.goto("https://www.linkedin.com/in/me/")
            await asyncio.sleep(3)

            if await check_captcha(page, linkedin_config, interactive=interactive) and not interactive:
                msg = "LinkedIn solicitó verificación CAPTCHA/2FA al abrir el perfil."
                update_portal_state("linkedin", "captcha_required", error=msg)
                return {"ok": False, "portal": "linkedin", "status": "captcha_required", "dry_run": False, "message": msg, "diff": None}

            current_web_data = await get_linkedin_profile_data(page, cv)
            diff = generate_diff(current_web_data, cv)

            with open(DIFF_FILE, "w", encoding="utf-8") as f:
                json.dump(diff, f, indent=2, ensure_ascii=False)

            if not diff["changes"]:
                update_portal_state("linkedin", "synchronized")
                mem["status"] = "success"
                mem["context"]["pending_improvements"] = []
                save_agent_memory("linkedin", mem)
                return {
                    "ok": True,
                    "portal": "linkedin",
                    "status": "synchronized",
                    "dry_run": False,
                    "diff": diff,
                    "changes_count": 0,
                    "message": "El perfil de LinkedIn ya está sincronizado con el CV local.",
                }

            effective_approve = auto_approve or os.environ.get("AUTO_APPROVE") == "True"
            if not effective_approve:
                if not interactive:
                    update_portal_state("linkedin", "pending")
                    return {
                        "ok": True,
                        "portal": "linkedin",
                        "status": "pending",
                        "dry_run": False,
                        "diff": diff,
                        "changes_count": len(diff["changes"]),
                        "message": "Diff generado. Se requiere confirmación explícita para aplicar cambios.",
                    }
                print("\n¿Desea aplicar físicamente estos cambios en su perfil de LinkedIn? (y/n): ", end="")
                loop = asyncio.get_running_loop()
                user_approval = await loop.run_in_executor(None, input)
                if user_approval.strip().lower() not in ("y", "yes"):
                    update_portal_state("linkedin", "pending")
                    mem["status"] = "pending"
                    save_agent_memory("linkedin", mem)
                    return {
                        "ok": False,
                        "portal": "linkedin",
                        "status": "pending",
                        "dry_run": False,
                        "diff": diff,
                        "changes_count": len(diff["changes"]),
                        "message": "Sincronización cancelada por el usuario.",
                    }

            log_info("Aplicando cambios físicos en LinkedIn...")
            has_errors = False
            error_details = []

            for change in diff["changes"]:
                if change["section"] == "titulo_profesional":
                    try:
                        await dismiss_promotional_popups(page)
                        edit_intro_btn = page.locator(
                            "a[href*='edit/intro']:visible, button[aria-label*='Edit introduction']:visible, "
                            "button[aria-label*='Editar presentación']:visible, button[aria-label*='Editar contacto']:visible, "
                            "button[aria-label*='Editar introducción']:visible, a[aria-label*='Editar perfil']:visible"
                        ).first
                        if not await edit_intro_btn.is_visible(timeout=2000):
                            intro_section = page.locator("section.artdeco-card").first
                            edit_intro_btn = intro_section.locator(
                                "a[href*='edit/intro']:visible, button:has(svg[data-test-icon*='pencil']):not([aria-label*='foto']):not([aria-label*='photo'])"
                            ).first
                        if await edit_intro_btn.is_visible(timeout=5000):
                            await edit_intro_btn.click()
                            await asyncio.sleep(3)
                            headline_input = page.locator(
                                "div[contenteditable='true'][role='textbox'], .ProseMirror, input[id*='headline'], textarea[id*='headline']"
                            ).first
                            if await headline_input.is_visible(timeout=5000):
                                await headline_input.click()
                                await page.keyboard.press("Control+A")
                                await page.keyboard.press("Backspace")
                                await page.keyboard.type(change["proposed"])
                                save_btn = page.locator(
                                    "button.pe-form-footer__action--submit:visible, button:has-text('Guardar'):visible, button:has-text('Save'):visible"
                                ).first
                                await save_btn.click()
                                await asyncio.sleep(4)
                                log_info("[+] Título profesional guardado físicamente en LinkedIn.")
                            else:
                                raise RuntimeError("No se encontró el campo de entrada del titular.")
                        else:
                            raise RuntimeError("No se encontró el botón para editar presentación.")
                    except Exception as intro_e:
                        has_errors = True
                        error_details.append(f"Edición del titular: {intro_e}")

                elif change["section"] == "resumen":
                    try:
                        await dismiss_promotional_popups(page)
                        edit_btn = page.locator(linkedin_config["selectors"]["edit_about_btn"]).first
                        if not await edit_btn.is_visible(timeout=2000):
                            about_section = page.locator("section:has(#about-card), section:has-text('Acerca de'), section:has-text('About')").first
                            edit_btn = about_section.locator(
                                "a[href*='summary/new']:visible, button[aria-label*='Editar «Acerca de»']:visible, "
                                "button[aria-label*='Editar extracto']:visible, button:has(svg[data-test-icon*='pencil'])"
                            ).first
                        if await edit_btn.is_visible(timeout=5000):
                            await edit_btn.click()
                            await asyncio.sleep(3)
                            textarea = page.locator(
                                "div[contenteditable='true'][role='textbox'], .ProseMirror, textarea[id*='about'], textarea[name*='summary']"
                            ).first
                            if await textarea.is_visible(timeout=5000):
                                await textarea.click()
                                await page.keyboard.press("Control+A")
                                await page.keyboard.press("Backspace")
                                await page.keyboard.type(change["proposed"])
                                save_btn = page.locator(
                                    "button.pe-form-footer__action--submit:visible, button:has-text('Guardar'):visible, button:has-text('Save'):visible"
                                ).first
                                await save_btn.click()
                                await asyncio.sleep(4)
                                log_info("[+] Resumen (Acerca de) guardado físicamente en LinkedIn.")
                            else:
                                raise RuntimeError("No se encontró el campo de resumen.")
                        else:
                            raise RuntimeError("No se encontró el botón para editar Acerca de.")
                    except Exception as inner_e:
                        has_errors = True
                        error_details.append(f"Edición de Acerca de: {inner_e}")

                elif change["section"] == "skills":
                    try:
                        await page.goto("https://www.linkedin.com/in/me/details/skills/")
                        await asyncio.sleep(4)
                        existing_skills = set()
                        try:
                            skill_links = await page.locator("a[href*='details/skills/edit/forms/']").all()
                            for link in skill_links:
                                aria_label = await link.get_attribute("aria-label") or ""
                                if "«" in aria_label and "»" in aria_label:
                                    existing_skills.add(aria_label.split("«")[1].split("»")[0].strip().lower())
                        except Exception:
                            pass

                        for raw_skill in change["proposed"]:
                            mapped_skill = skills_map.get(raw_skill, raw_skill)
                            if mapped_skill.lower() in existing_skills or raw_skill.lower() in existing_skills:
                                continue
                            await page.goto("https://www.linkedin.com/in/me/details/skills/")
                            await asyncio.sleep(3)
                            await dismiss_promotional_popups(page)
                            add_skill_btn = page.locator(
                                "a[href*='skills/edit/forms/new']:visible, button[aria-label*='Añadir aptitud']:visible, button[aria-label*='Add skill']:visible"
                            ).first
                            if await add_skill_btn.is_visible(timeout=4000):
                                await add_skill_btn.click()
                                skill_search_input = page.locator(
                                    "input[data-testid='typeahead-input']:visible, input[placeholder*='Aptitud']:visible, input[placeholder*='Skill']:visible"
                                ).first
                                if await skill_search_input.is_visible(timeout=4000):
                                    await skill_search_input.click()
                                    await page.keyboard.press("Control+A")
                                    await page.keyboard.press("Backspace")
                                    await page.keyboard.type(mapped_skill)
                                    await asyncio.sleep(2)
                                    await page.keyboard.press("ArrowDown")
                                    await asyncio.sleep(1)
                                    await page.keyboard.press("Enter")
                                    await asyncio.sleep(1.5)
                                    save_skill_btn = page.locator(
                                        "button.pe-form-footer__action--submit:visible, button:has-text('Guardar'):visible, button:has-text('Save'):visible"
                                    ).first
                                    if await save_skill_btn.is_visible(timeout=3000):
                                        if await save_skill_btn.get_attribute("disabled") is None:
                                            await save_skill_btn.click()
                                            await asyncio.sleep(3)
                    except Exception as skills_e:
                        has_errors = True
                        error_details.append(f"Adición de aptitudes: {skills_e}")

            if has_errors:
                raise RuntimeError(f"Sincronización incompleta con errores: {'; '.join(error_details)}")

            log_info("Sincronización de LinkedIn finalizada con éxito.")
            update_portal_state("linkedin", "synchronized")
            mem["status"] = "success"
            mem["context"]["optimizations_made"] = list(set(mem["context"]["optimizations_made"] + [
                "Sincronización del perfil de LinkedIn completada.",
            ]))
            mem["context"]["pending_improvements"] = []
            save_agent_memory("linkedin", mem)
            return {
                "ok": True,
                "portal": "linkedin",
                "status": "synchronized",
                "dry_run": False,
                "diff": diff,
                "changes_count": len(diff["changes"]),
                "message": "Sincronización de LinkedIn completada exitosamente.",
            }

        except Exception as e:
            await log_failure("linkedin", str(e), page)
            mem["status"] = "error"
            mem["context"]["known_issues"] = list(set(mem["context"]["known_issues"] + [str(e)]))
            save_agent_memory("linkedin", mem)
            return {
                "ok": False,
                "portal": "linkedin",
                "status": "error",
                "dry_run": False,
                "diff": None,
                "changes_count": 0,
                "message": str(e),
            }
        finally:
            await context.close()


async def sync_github_link_to_linkedin(
    github_url: str = "https://github.com/fredy-camargo",
    dry_run: bool = False,
    interactive: bool = False,
) -> Dict[str, Any]:
    """Agrega el enlace de GitHub en LinkedIn (Contact Info -> Websites o Acerca de)."""
    normalized_url = github_url.strip()
    if not normalized_url.startswith(("http://", "https://")):
        normalized_url = "https://" + normalized_url

    if dry_run:
        return {
            "ok": True,
            "portal": "linkedin",
            "status": "preview",
            "dry_run": True,
            "github_url": normalized_url,
            "message": f"Vista previa: se vincularía {normalized_url} en Contact Info / Acerca de de LinkedIn sin tocar la web.",
        }

    with open(PORTALS_CONFIG_FILE, "r", encoding="utf-8") as f:
        linkedin_config = json.load(f)["linkedin"]

    user_data_dir = os.path.join(CONFIG_DIR, "user_data_linkedin")
    headless = os.environ.get("PLAYWRIGHT_HEADLESS", "False").lower() in ("true", "1")
    if not interactive and "PLAYWRIGHT_HEADLESS" not in os.environ:
        headless = True
    slow_mo = int(os.environ.get("PLAYWRIGHT_SLOW_MO", "1200"))

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            headless=headless,
            slow_mo=slow_mo,
            viewport={"width": 1280, "height": 720},
        )
        page = await context.new_page()

        try:
            await page.goto("https://www.linkedin.com/in/me/")
            await asyncio.sleep(3)

            if await check_captcha(page, linkedin_config, interactive=interactive) and not interactive:
                msg = "LinkedIn presentó un reto CAPTCHA/2FA. Resuélvelo manualmente antes de vincular GitHub."
                update_portal_state("linkedin", "captcha_required", error=msg)
                return {"ok": False, "portal": "linkedin", "status": "captcha_required", "github_url": normalized_url, "message": msg}

            if "login" in page.url.lower() or "authwall" in page.url.lower():
                msg = "Sesión de LinkedIn no autenticada en config/user_data_linkedin."
                update_portal_state("linkedin", "login_required", error=msg)
                return {"ok": False, "portal": "linkedin", "status": "login_required", "github_url": normalized_url, "message": msg}

            await dismiss_promotional_popups(page)

            # 1. Intentar agregar en Contact Info -> Websites (abriendo el modal por clic)
            ci_trigger = page.locator("a[href*='overlay/contact-info']:visible").first
            if await ci_trigger.is_visible(timeout=4000):
                await ci_trigger.click()
                await asyncio.sleep(2.5)
            else:
                await page.goto("https://www.linkedin.com/in/me/overlay/contact-info/")
                await asyncio.sleep(2.5)

            if await check_captcha(page, linkedin_config, interactive=interactive) and not interactive:
                return {
                    "ok": False,
                    "portal": "linkedin",
                    "status": "captcha_required",
                    "github_url": normalized_url,
                    "message": "CAPTCHA/2FA requerido al abrir Contact Info.",
                }

            modal_content = await page.content()
            slug = normalized_url.replace("https://", "").replace("http://", "").lower()
            encoded_slug = slug.replace("/", "%2F")
            if slug in modal_content.lower() or encoded_slug in modal_content.lower():
                update_portal_state("linkedin", "synchronized", last_section="github_contact_info")
                return {
                    "ok": True,
                    "portal": "linkedin",
                    "status": "synchronized",
                    "github_url": normalized_url,
                    "message": f"El enlace {normalized_url} ya existe en Contact Info de LinkedIn.",
                }

            edit_contact_btn = page.locator(
                "a[href*='edit/forms/contact-info']:visible, a[href*='edit/contact-info']:visible, "
                "button[aria-label*='Editar información de contacto']:visible, button[aria-label*='Edit contact info']:visible"
            ).first
            if await edit_contact_btn.is_visible(timeout=3000):
                await edit_contact_btn.click()
                await asyncio.sleep(2.5)

                dlg = page.locator("dialog[open], div[role='dialog']").filter(
                    has_text="información de contacto"
                ).first
                if await dlg.count() == 0:
                    dlg = page.locator("dialog[open], div[role='dialog']").first

                add_site_btn = dlg.locator(
                    "button:has-text('Añadir sitio web'):visible, button:has-text('Add website'):visible, "
                    "button:has-text('Add a website'):visible"
                ).first
                if await add_site_btn.is_visible(timeout=3000):
                    await add_site_btn.scroll_into_view_if_needed()
                    await add_site_btn.click()
                    await asyncio.sleep(1.5)

                url_inputs = dlg.locator(
                    "input[id*='website']:visible, input[name*='website']:visible, "
                    "input[type='url']:visible, input[type='text']:visible"
                )
                if await url_inputs.count() > 0:
                    target_input = url_inputs.last
                    await target_input.scroll_into_view_if_needed()
                    await target_input.fill(normalized_url)
                    selects = dlg.locator("select:visible")
                    if await selects.count() > 0:
                        last_sel = selects.last
                        opts = await last_sel.locator("option").all_inner_texts()
                        for opt in opts:
                            if any(k in opt.lower() for k in ("cartera", "portafolio", "portfolio", "personal")):
                                await last_sel.select_option(label=opt)
                                break
                    save_btn = dlg.locator(
                        "button.pe-form-footer__action--submit:visible, button:has-text('Guardar'):visible, button:has-text('Save'):visible"
                    ).last
                    if await save_btn.is_visible(timeout=3000):
                        await save_btn.scroll_into_view_if_needed()
                        await save_btn.click()
                        await asyncio.sleep(3)
                        update_portal_state("linkedin", "synchronized", last_section="github_contact_info")
                        return {
                            "ok": True,
                            "portal": "linkedin",
                            "status": "synchronized",
                            "github_url": normalized_url,
                            "message": f"Enlace {normalized_url} agregado exitosamente en Contact Info -> Websites.",
                        }

            # 2. Fallback: agregar enlace en sección Acerca de
            await page.goto("https://www.linkedin.com/in/me/")
            await asyncio.sleep(3)
            await dismiss_promotional_popups(page)
            edit_about = page.locator(linkedin_config["selectors"]["edit_about_btn"]).first
            if await edit_about.is_visible(timeout=4000):
                await edit_about.click()
                await asyncio.sleep(2.5)
                textarea = page.locator(
                    "div[contenteditable='true'][role='textbox'], .ProseMirror, textarea[id*='about'], textarea[name*='summary']"
                ).first
                if await textarea.is_visible(timeout=4000):
                    current_about = (await textarea.inner_text()).strip()
                    if normalized_url.lower() not in current_about.lower():
                        updated_about = f"{current_about}\n\nPortafolio GitHub: {normalized_url}".strip()
                        await textarea.click()
                        await page.keyboard.press("Control+A")
                        await page.keyboard.press("Backspace")
                        await page.keyboard.type(updated_about)
                        save_btn = page.locator(
                            "button.pe-form-footer__action--submit:visible, button:has-text('Guardar'):visible, button:has-text('Save'):visible"
                        ).first
                        await save_btn.click()
                        await asyncio.sleep(3)
                    update_portal_state("linkedin", "synchronized", last_section="github_about")
                    return {
                        "ok": True,
                        "portal": "linkedin",
                        "status": "synchronized",
                        "github_url": normalized_url,
                        "message": f"Enlace {normalized_url} incluido en sección Acerca de de LinkedIn.",
                    }

            return {
                "ok": False,
                "portal": "linkedin",
                "status": "error",
                "github_url": normalized_url,
                "message": "No fue posible abrir el modal editable de Contact Info ni Acerca de en LinkedIn.",
            }

        except Exception as e:
            await log_failure("linkedin", f"sync_github_link_to_linkedin: {e}", page)
            return {
                "ok": False,
                "portal": "linkedin",
                "status": "error",
                "github_url": normalized_url,
                "message": str(e),
            }
        finally:
            await context.close()


if __name__ == "__main__":
    asyncio.run(sync_linkedin_profile("es"))
