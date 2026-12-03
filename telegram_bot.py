import asyncio
import inspect
import json
import os
import sys
import tempfile
from typing import Any, Optional

import edge_tts
from google import genai
from google.genai import types
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from harness import (
    BASE_DIR,
    check_destructive_guardrail,
    load_env,
    log_info,
    sanitize_gemini_text,
)
from orchestrator import (
    generate_all_docs,
    get_project_status,
    run_portal_sync,
    run_translation_pipeline,
)
from subagent_translator import audit_cv_profile

load_env()

VOICE_NAME = "es-CO-SalomeNeural"
GEMINI_MODEL = "gemini-2.5-flash"
TELEGRAM_MAX_LEN = 4000


def is_user_authorized(user_id: int, allowed_id_raw: str | None) -> tuple[bool, str]:
    """Valida si el ID numérico de Telegram está autorizado (Zero-Trust)."""
    if allowed_id_raw is None or not str(allowed_id_raw).strip():
        return (False, "discovery")
    try:
        allowed_id = int(str(allowed_id_raw).strip())
    except ValueError:
        return (False, "denied")
    if isinstance(user_id, bool):
        return (False, "denied")
    if int(user_id) == allowed_id:
        return (True, "authorized")
    return (False, "denied")


async def _call_maybe_async(func: Any, *args: Any, **kwargs: Any) -> Any:
    """Ejecuta funciones síncronas o asíncronas sin bloquear el event loop."""
    if inspect.iscoroutinefunction(func):
        return await func(*args, **kwargs)
    result = await asyncio.to_thread(func, *args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


async def _send_long_message(message: Any, text: str, reply_markup: Any = None) -> None:
    """Envía textos largos divididos en bloques seguros para el límite de Telegram."""
    clean_text = (text or "").strip() or "Sin contenido para mostrar."
    if len(clean_text) <= TELEGRAM_MAX_LEN:
        await message.reply_text(clean_text, reply_markup=reply_markup)
        return

    chunks: list[str] = []
    remaining = clean_text
    while len(remaining) > TELEGRAM_MAX_LEN:
        split_at = remaining.rfind("\n", 0, TELEGRAM_MAX_LEN)
        if split_at <= 0:
            split_at = TELEGRAM_MAX_LEN
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)

    for idx, chunk in enumerate(chunks):
        markup = reply_markup if idx == len(chunks) - 1 else None
        await message.reply_text(chunk, reply_markup=markup)


async def _check_access(update: Update) -> bool:
    """Puerta Zero-Trust: aplica lista blanca estricta o modo autodescubrimiento."""
    user = update.effective_user
    message = update.effective_message
    if user is None:
        return False

    allowed_raw = os.environ.get("TELEGRAM_ALLOWED_USER_ID")
    authorized, mode = is_user_authorized(user.id, allowed_raw)

    if mode == "discovery":
        discovery_msg = (
            "Modo autodescubrimiento activo.\n"
            f"Tu ID numérico de Telegram es: {user.id}\n\n"
            "Por seguridad Zero-Trust, ningún comando está habilitado todavía.\n"
            "Agrega esta línea en tu archivo .env y reinicia el bot:\n"
            f"TELEGRAM_ALLOWED_USER_ID={user.id}"
        )
        if update.callback_query is not None:
            await update.callback_query.answer()
        if message is not None:
            await message.reply_text(discovery_msg)
        return False

    if not authorized:
        log_info(f"Intento de acceso no autorizado en Telegram por user_id={user.id}")
        if update.callback_query is not None:
            await update.callback_query.answer("Acceso denegado.", show_alert=True)
        if message is not None:
            await message.reply_text("Acceso denegado.")
        return False

    return True


def _load_master_cv_context(lang: str = "es") -> dict[str, Any]:
    """Carga el CV maestro desde BASE_DIR/data de forma segura."""
    cv_path = os.path.join(BASE_DIR, "data", f"cv_master_{lang}.json")
    if not os.path.exists(cv_path):
        return {}
    try:
        with open(cv_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


async def synthesize_voice_reply(text: str) -> str:
    """Sintetiza texto a MP3 temporal usando edge-tts (es-CO-SalomeNeural)."""
    clean_text = (text or "").strip()
    if not clean_text:
        clean_text = "No hay texto disponible para sintetizar."

    tmp = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
    tmp_path = tmp.name
    tmp.close()

    try:
        communicate = edge_tts.Communicate(clean_text, VOICE_NAME)
        await communicate.save(tmp_path)
        return tmp_path
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


def _format_status_text(status_data: Any) -> str:
    if not isinstance(status_data, dict):
        return f"Estado del proyecto:\n{status_data}"

    lines = ["Estado actual de Career Sync Agent:"]
    last_sync = status_data.get("last_sync_date") or status_data.get("last_sync") or "Nunca"
    lines.append(f"- Última sincronización: {last_sync}")

    hashes = status_data.get("cv_hashes") or {}
    if isinstance(hashes, dict) and hashes:
        lines.append(f"- Hash CV ES: {(hashes.get('es') or 'N/D')[:12]}")
        lines.append(f"- Hash CV EN: {(hashes.get('en') or 'N/D')[:12]}")

    portals = status_data.get("portals") or {}
    if isinstance(portals, dict) and portals:
        lines.append("\nPortales:")
        for portal_name, p_info in portals.items():
            if isinstance(p_info, dict):
                p_status = p_info.get("status", "desconocido")
                p_date = p_info.get("last_sync_date") or "Nunca"
                lines.append(f"- {portal_name.capitalize()}: {p_status} (última: {p_date})")
                if p_info.get("error_log"):
                    lines.append(f"  Detalle: {p_info.get('error_log')}")
            else:
                lines.append(f"- {portal_name.capitalize()}: {p_info}")

    return "\n".join(lines)


def _format_audit_text(audit_data: Any) -> str:
    if not isinstance(audit_data, dict):
        return f"Auditoría ATS:\n{audit_data}"

    lines = ["Auditoría ATS y Perfil Profesional:"]
    score = audit_data.get("ats_score", audit_data.get("score"))
    if score is not None:
        lines.append(f"- Puntaje ATS estimado: {score}/100")

    metrics_count = audit_data.get("metrics_count")
    if metrics_count is not None:
        lines.append(f"- Logros con métricas: {metrics_count}")

    verbs_ratio = audit_data.get("action_verbs_ratio")
    if verbs_ratio is not None:
        lines.append(f"- Ratio verbos de acción: {int(round(float(verbs_ratio) * 100))}%")

    if "has_github" in audit_data or "has_linkedin" in audit_data:
        gh_txt = "Sí" if audit_data.get("has_github") else "No"
        li_txt = "Sí" if audit_data.get("has_linkedin") else "No"
        lines.append(f"- Enlaces: LinkedIn ({li_txt}), GitHub ({gh_txt})")

    consistency = audit_data.get("es_en_consistency")
    if isinstance(consistency, dict):
        cons_ok = "Consistente" if consistency.get("is_consistent") else "Con diferencias"
        lines.append(f"- Consistencia ES/EN: {cons_ok}")

    summary = audit_data.get("summary") or audit_data.get("resumen")
    if summary:
        lines.append(f"- Resumen: {summary}")

    findings = audit_data.get("findings") or audit_data.get("hallazgos") or []
    if findings:
        lines.append("\nHallazgos principales:")
        for item in findings[:6]:
            lines.append(f"• {item}")

    proposals = audit_data.get("proposals") or audit_data.get("propuestas") or []
    if proposals:
        lines.append("\nPropuestas clave de mejora:")
        for prop in proposals[:6]:
            if isinstance(prop, dict):
                title = prop.get("title") or prop.get("area") or "Mejora"
                detail = prop.get("recommendation") or prop.get("proposed") or prop.get("detail") or str(prop)
                lines.append(f"• {title}: {detail}")
            else:
                lines.append(f"• {prop}")

    return "\n".join(lines)


async def cmd_start_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return
    text = (
        "Bienvenido a Career Sync Agent (Telegram).\n\n"
        "Comandos disponibles:\n"
        "/status - Estado del CV, portales y última sincronización\n"
        "/translate - Traducir y optimizar el CV maestro al inglés\n"
        "/generate - Generar documentos Word (.docx) en ES y EN\n"
        "/cv - Enviar ambos archivos .docx al chat\n"
        "/audit - Ejecutar auditoría ATS del perfil profesional\n"
        "/sync_linkedin - Previsualizar diff y confirmar sincronización con LinkedIn\n"
        "/voz [texto] - Enviar nota de voz neuronal (es-CO-SalomeNeural)\n"
        "/help - Mostrar esta ayuda\n\n"
        "También puedes enviarme consultas de texto libre o notas de voz."
    )
    await update.effective_message.reply_text(text)


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return
    status_data = await _call_maybe_async(get_project_status)
    await _send_long_message(update.effective_message, _format_status_text(status_data))


async def cmd_translate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return
    await update.effective_message.reply_text("Iniciando traducción y optimización ATS del CV al inglés...")
    result = await _call_maybe_async(run_translation_pipeline)
    if isinstance(result, dict):
        if result.get("ok"):
            titulo = result.get("titulo_profesional") or ""
            msg = result.get("message") or "Traducción y validación del CV en inglés completadas."
            if titulo:
                msg += f"\nTítulo optimizado: {titulo}"
        else:
            msg = result.get("message") or "No fue posible completar la traducción. Verifica GEMINI_API_KEY."
        await _send_long_message(update.effective_message, msg)
    elif result:
        nombre = getattr(result, "nombre", "")
        titulo = getattr(result, "titulo_profesional", "")
        msg = f"Traducción completada con éxito para {nombre} ({titulo}).".strip()
        await _send_long_message(update.effective_message, msg)
    else:
        await update.effective_message.reply_text(
            "No fue posible completar la traducción. Verifica que GEMINI_API_KEY esté configurada en .env."
        )


async def cmd_generate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return
    await update.effective_message.reply_text("Generando documentos Word (.docx) en español e inglés...")
    result = await _call_maybe_async(generate_all_docs)
    if isinstance(result, dict):
        files = result.get("files") or result.get("generated") or []
        msg = result.get("message") or "Documentos Word generados correctamente."
        if files:
            msg += "\n" + "\n".join(f"- {f}" for f in files)
    elif result:
        msg = "Documentos Word generados correctamente en docs/."
    else:
        msg = "Hubo un problema al generar los documentos Word."
    await _send_long_message(update.effective_message, msg)


async def cmd_cv(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return

    doc_es = os.path.join(BASE_DIR, "docs", "HV_Fredy_Camargo_es.docx")
    doc_en = os.path.join(BASE_DIR, "docs", "HV_Fredy_Camargo_en.docx")

    if not os.path.exists(doc_es) or not os.path.exists(doc_en):
        await update.effective_message.reply_text("Falta algún archivo .docx. Generando documentos primero...")
        await _call_maybe_async(generate_all_docs)

    sent_any = False
    for path, caption in [
        (doc_es, "Hoja de Vida (Español)"),
        (doc_en, "Resume / CV (English)"),
    ]:
        if os.path.exists(path):
            with open(path, "rb") as doc_file:
                await update.effective_message.reply_document(
                    document=doc_file,
                    filename=os.path.basename(path),
                    caption=caption,
                )
            sent_any = True

    if not sent_any:
        await update.effective_message.reply_text("No se encontraron los archivos .docx en docs/.")


async def cmd_audit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return
    await update.effective_message.reply_text("Ejecutando auditoría ATS del perfil...")
    audit_data = await _call_maybe_async(audit_cv_profile, "es")
    await _send_long_message(update.effective_message, _format_audit_text(audit_data))


async def cmd_sync_linkedin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return
    await update.effective_message.reply_text("Generando vista previa (dry-run) de cambios para LinkedIn...")

    preview = await _call_maybe_async(
        run_portal_sync,
        "linkedin",
        dry_run=True,
        auto_approve=False,
        interactive=False,
    )

    diff_path = os.path.join(BASE_DIR, "diff_proposed.json")
    diff_content: Any = None
    if isinstance(preview, dict) and preview.get("diff") is not None:
        diff_content = preview.get("diff")
    elif os.path.exists(diff_path):
        try:
            with open(diff_path, "r", encoding="utf-8") as f:
                diff_content = json.load(f)
        except Exception:
            diff_content = None

    if isinstance(preview, dict) and preview.get("status") == "captcha_required":
        await update.effective_message.reply_text(
            preview.get("message")
            or "LinkedIn solicitó verificación CAPTCHA/2FA. Inicia sesión manualmente en el navegador local antes de sincronizar."
        )
        return

    diff_text = json.dumps(diff_content or preview, indent=2, ensure_ascii=False)
    if len(diff_text) > 3200:
        diff_text = diff_text[:3200] + "\n... (truncado)"

    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Confirmar", callback_data="sync_linkedin:confirm"),
                InlineKeyboardButton("Cancelar", callback_data="sync_linkedin:cancel"),
            ]
        ]
    )
    await _send_long_message(
        update.effective_message,
        f"Cambios propuestos para LinkedIn (dry-run):\n\n{diff_text}\n\n¿Deseas aplicar estos cambios?",
        reply_markup=keyboard,
    )


async def handle_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return

    query = update.callback_query
    if query is None:
        return
    await query.answer()

    data = query.data or ""
    if data == "sync_linkedin:cancel":
        await query.edit_message_text("Sincronización con LinkedIn cancelada por el usuario.")
        return

    if data == "sync_linkedin:confirm":
        await query.edit_message_text("Aplicando sincronización confirmada en LinkedIn...")
        result = await _call_maybe_async(
            run_portal_sync,
            "linkedin",
            dry_run=False,
            auto_approve=True,
            interactive=False,
        )
        if isinstance(result, dict):
            status = result.get("status", "unknown")
            msg = result.get("message") or f"Resultado de sincronización LinkedIn: {status}"
        elif result:
            msg = "Sincronización con LinkedIn completada correctamente."
        else:
            msg = "La sincronización con LinkedIn finalizó con errores. Revisa logs/execution.log."
        await _send_long_message(update.effective_message, msg)


async def cmd_voz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return

    custom_text = " ".join(context.args).strip() if context.args else ""
    if custom_text:
        try:
            check_destructive_guardrail(custom_text)
        except ValueError as err:
            await update.effective_message.reply_text(f"Solicitud bloqueada por seguridad: {err}")
            return
        speech_text = custom_text
    else:
        status_data = await _call_maybe_async(get_project_status)
        cv_data = _load_master_cv_context("es")
        nombre = cv_data.get("nombre", "Fredy Camargo")
        titulo = cv_data.get("titulo_profesional", "Especialista en Datos y Finanzas")
        portals = status_data.get("portals", {}) if isinstance(status_data, dict) else {}
        linkedin_st = (portals.get("linkedin") or {}).get("status", "pendiente")
        indeed_st = (portals.get("indeed") or {}).get("status", "pendiente")
        speech_text = (
            f"Hola. Resumen del perfil de {nombre}, {titulo}. "
            f"El estado actual en LinkedIn es {linkedin_st}, y en Indeed es {indeed_st}. "
            "Los documentos maestros están listos para consulta y sincronización."
        )

    audio_path: Optional[str] = None
    try:
        audio_path = await synthesize_voice_reply(speech_text)
        with open(audio_path, "rb") as audio_file:
            await update.effective_message.reply_voice(
                voice=audio_file,
                caption="Resumen de voz (es-CO-SalomeNeural)",
            )
    except Exception as err:
        log_info(f"Error generando nota de voz: {err}")
        await update.effective_message.reply_text(f"No se pudo generar la nota de voz: {err}")
    finally:
        if audio_path and os.path.exists(audio_path):
            os.unlink(audio_path)


def _ask_gemini_with_cv(user_prompt: str, audio_bytes: Optional[bytes] = None, mime_type: str = "audio/ogg") -> str:
    """Consulta Gemini con contexto del CV y sanitiza estrictamente la salida."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("MISSING_GEMINI_API_KEY")

    cv_context = _load_master_cv_context("es")
    cv_snippet = json.dumps(cv_context, ensure_ascii=False) if cv_context else "{}"

    system_instruction = (
        "Eres el asistente ejecutivo de carrera profesional de Fredy Camargo. "
        "Responde siempre en español claro, preciso y profesional usando el siguiente CV maestro como referencia.\n"
        f"CV_MAESTRO_ES: {cv_snippet}"
    )

    contents: list[Any] = [system_instruction]
    if audio_bytes is not None:
        contents.append(types.Part.from_bytes(data=audio_bytes, mime_type=mime_type))
    contents.append(user_prompt)

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=contents,
    )
    return sanitize_gemini_text(response)


async def handle_voice_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return

    message = update.effective_message
    if message is None:
        return

    caption = (message.caption or "").strip()
    if caption:
        try:
            check_destructive_guardrail(caption)
        except ValueError as err:
            await message.reply_text(f"Consulta bloqueada por seguridad: {err}")
            return

    media = message.voice or message.audio
    if media is None:
        return

    tmp = tempfile.NamedTemporaryFile(suffix=".ogg", delete=False)
    tmp_path = tmp.name
    tmp.close()

    try:
        tg_file = await media.get_file()
        await tg_file.download_to_drive(custom_path=tmp_path)

        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            await message.reply_text(
                "Nota de voz recibida y eliminada de forma segura. "
                "Configura GEMINI_API_KEY en .env para transcribir y responder notas de voz con Gemini."
            )
            return

        with open(tmp_path, "rb") as f:
            audio_bytes = f.read()

        mime_type = getattr(media, "mime_type", None) or "audio/ogg"
        prompt = (
            "Transcribe brevemente el audio recibido en español y responde a la consulta del usuario "
            "de forma ejecutiva."
        )
        if caption:
            prompt += f" Contexto adicional del mensaje: {caption}"

        reply_text = await asyncio.to_thread(_ask_gemini_with_cv, prompt, audio_bytes, mime_type)
        try:
            check_destructive_guardrail(reply_text)
        except ValueError as err:
            await message.reply_text(f"Consulta bloqueada por seguridad: {err}")
            return

        await _send_long_message(message, reply_text)
    except Exception as err:
        log_info(f"Error procesando nota de voz en Telegram: {err}")
        await message.reply_text("Ocurrió un error al procesar la nota de voz.")
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _check_access(update):
        return

    message = update.effective_message
    if message is None or not message.text:
        return

    user_text = message.text.strip()
    try:
        check_destructive_guardrail(user_text)
    except ValueError as err:
        await message.reply_text(f"Consulta bloqueada por seguridad: {err}")
        return

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        await message.reply_text(
            "GEMINI_API_KEY no está configurada en .env, por lo que el chat libre con IA está desactivado.\n"
            "Puedes seguir usando los comandos /status, /generate, /cv, /audit, /sync_linkedin y /voz."
        )
        return

    try:
        reply_text = await asyncio.to_thread(_ask_gemini_with_cv, user_text)
        await _send_long_message(message, reply_text)
    except Exception as err:
        log_info(f"Error en asistente Gemini de Telegram: {err}")
        await message.reply_text("No pude procesar tu consulta con Gemini en este momento.")


def build_application(token: str) -> Application:
    """Construye la aplicación de python-telegram-bot con todos sus handlers."""
    app = ApplicationBuilder().token(token).build()
    app.add_handler(CommandHandler(["start", "help"], cmd_start_help))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("translate", cmd_translate))
    app.add_handler(CommandHandler("generate", cmd_generate))
    app.add_handler(CommandHandler("cv", cmd_cv))
    app.add_handler(CommandHandler("audit", cmd_audit))
    app.add_handler(CommandHandler("sync_linkedin", cmd_sync_linkedin))
    app.add_handler(CommandHandler("voz", cmd_voz))
    app.add_handler(CallbackQueryHandler(handle_callback_query))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice_message))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    return app


def main() -> int:
    load_env()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print(
            "\n[INFO] TELEGRAM_BOT_TOKEN no está configurado en .env.\n"
            "Para activar el bot de Telegram sigue estos pasos:\n"
            "1. Abre Telegram y busca @BotFather (https://t.me/BotFather).\n"
            "2. Envía el comando /newbot y sigue las instrucciones para elegir nombre y usuario.\n"
            "3. Copia el token HTTP API que te entrega @BotFather.\n"
            "4. Agrégalo en tu archivo .env: TELEGRAM_BOT_TOKEN=tu_token_aqui\n"
            "5. Ejecuta nuevamente el bot y envíale tu primer mensaje para descubrir tu TELEGRAM_ALLOWED_USER_ID.\n"
        )
        return 0

    log_info("Iniciando bot de Telegram de Career Sync Agent...")
    app = build_application(token)
    app.run_polling(allowed_updates=Update.ALL_TYPES)
    return 0


if __name__ == "__main__":
    sys.exit(main())
