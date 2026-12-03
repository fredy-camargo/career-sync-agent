import os
import re
import json
import tempfile
from typing import Optional, Dict, Any, List
from datetime import datetime
from google import genai
from google.genai import types
from models import CVMaster, AuditResult
from harness import (
    CONFIG_DIR,
    DATA_DIR,
    load_env,
    log_info,
    load_agent_memory,
    save_agent_memory,
    sanitize_gemini_text,
)

# Asegurar entorno cargado
load_env()

_STRONG_ACTION_VERBS_ES = {
    "lideré", "lidere", "optimicé", "optimice", "automaticé", "automatice",
    "desarrollé", "desarrolle", "diseñé", "disene", "implementé", "implemente",
    "gestioné", "gestione", "consolidé", "consolide", "analicé", "analice",
    "administré", "administre", "impulsé", "impulse", "preparé", "prepare",
    "elaboré", "elabore", "actué", "actue", "contribuí", "contribui",
    "desplegué", "desplegue", "reduje", "incrementé", "incremente",
    "liderazgo", "optimización", "automatización", "diseño", "despliegue",
}

_STRONG_ACTION_VERBS_EN = {
    "led", "optimized", "automated", "developed", "designed", "implemented",
    "managed", "consolidated", "analyzed", "administered", "drove", "prepared",
    "drafted", "partnered", "contributed", "deployed", "maintained", "reduced",
    "increased", "architected", "built", "spearheaded", "streamlined",
}

_WEAK_PHRASES = (
    "fui responsable",
    "responsable de",
    "responsible for",
    "helped with",
    "participación en",
    "participated in",
    "apoyo en",
    "supported",
)

_METRIC_PATTERN = re.compile(
    r"(\d+(?:[.,]\d+)?\s*(?:%|horas|hours|minutos|minutes|días|days|años|years|empresas|compañías|companies|x)|\b(?:4 horas|5 minutos|1\.5 horas|4 días|tres compañías|three companies)\b)",
    re.IGNORECASE,
)


def _atomic_write_text(target_path: str, content: str) -> None:
    """Escribe contenido de forma atómica usando un archivo temporal y os.replace."""
    parent_dir = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=parent_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(content)
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def run_translation() -> Optional[CVMaster]:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("[-] Error: GEMINI_API_KEY no encontrada en las variables de entorno.")
        return None

    input_path = os.path.join(DATA_DIR, "cv_master_es.json")
    output_path = os.path.join(DATA_DIR, "cv_master_en.json")
    prompt_template_path = os.path.join(CONFIG_DIR, "ats_prompt_template.txt")

    if not os.path.exists(input_path):
        print(f"[-] Error: Archivo de CV origen '{input_path}' no existe.")
        return None

    if not os.path.exists(prompt_template_path):
        print(f"[-] Error: Plantilla de prompt '{prompt_template_path}' no existe.")
        return None

    log_info("Iniciando traducción y optimización ATS del CV al inglés...")

    mem = load_agent_memory("translator")
    mem["status"] = "running"
    mem["last_execution"] = datetime.now().isoformat()
    save_agent_memory("translator", mem)

    with open(input_path, "r", encoding="utf-8") as f:
        cv_data_es = json.load(f)

    with open(prompt_template_path, "r", encoding="utf-8") as f:
        prompt_template = f.read()

    schema_json = json.dumps(CVMaster.model_json_schema(), indent=2)
    input_json_str = json.dumps(cv_data_es, indent=2, ensure_ascii=False)

    prompt = (
        prompt_template
        .replace("{input_json}", input_json_str)
        .replace("{json_schema}", schema_json)
    )

    if mem["context"]["optimizations_made"] or mem["context"]["pending_improvements"]:
        prompt += "\n\n--- INSTRUCCIONES DE MEMORIA ADICIONALES ---"
        if mem["context"]["optimizations_made"]:
            prompt += "\nHistorial de optimizaciones exitosas a mantener:\n"
            prompt += "\n".join(f"- {opt}" for opt in mem["context"]["optimizations_made"])
        if mem["context"]["pending_improvements"]:
            prompt += "\nMejoras pendientes que debes intentar perfeccionar en esta corrida:\n"
            prompt += "\n".join(f"- {p}" for p in mem["context"]["pending_improvements"])
        prompt += "\n--------------------------------------------"

    client = genai.Client(api_key=api_key)

    try:
        log_info("Enviando petición a la API de Google Gemini (gemini-2.5-flash)...")
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=CVMaster,
                temperature=0.2,
            ),
        )

        clean_json_text = sanitize_gemini_text(response)
        validated_cv = CVMaster.model_validate_json(clean_json_text)

        formatted_json = json.dumps(validated_cv.model_dump(), indent=2, ensure_ascii=False)
        _atomic_write_text(output_path, formatted_json + "\n")

        log_info(f"Traducción completada con éxito. Guardado en: {output_path}")

        mem["status"] = "success"
        mem["context"]["optimizations_made"] = list(set(mem["context"]["optimizations_made"] + [
            "Traducción y optimización ATS de la hoja de vida al inglés.",
            "Estructuración de logros STAR con métricas y verbos fuertes.",
        ]))
        mem["context"]["pending_improvements"] = []
        save_agent_memory("translator", mem)

        return validated_cv

    except Exception as e:
        log_info(f"Error durante la traducción/optimización ATS: {str(e)}")
        print(f"[-] Falló la traducción: {e}")

        mem["status"] = "error"
        mem["context"]["known_issues"] = list(set(mem["context"]["known_issues"] + [str(e)]))
        save_agent_memory("translator", mem)

        return None


def _load_cv_safe(lang: str) -> Optional[CVMaster]:
    cv_path = os.path.join(DATA_DIR, f"cv_master_{lang}.json")
    if not os.path.exists(cv_path):
        return None
    with open(cv_path, "r", encoding="utf-8") as f:
        return CVMaster.model_validate(json.load(f))


def _check_es_en_consistency(cv_es: Optional[CVMaster], cv_en: Optional[CVMaster]) -> Dict[str, Any]:
    if not cv_es or not cv_en:
        return {
            "both_present": False,
            "is_consistent": False,
            "issues": ["Falta la versión en español o en inglés del CV maestro."],
        }
    issues: List[str] = []
    if len(cv_es.experiencia) != len(cv_en.experiencia):
        issues.append(
            f"Cantidad de experiencias distinta: ES={len(cv_es.experiencia)} vs EN={len(cv_en.experiencia)}."
        )
    if len(cv_es.educacion) != len(cv_en.educacion):
        issues.append(
            f"Cantidad de registros de educación distinta: ES={len(cv_es.educacion)} vs EN={len(cv_en.educacion)}."
        )
    if (cv_es.contacto.github or "") != (cv_en.contacto.github or ""):
        issues.append("El campo contacto.github difiere entre ES y EN.")
    if cv_es.contacto.linkedin != cv_en.contacto.linkedin:
        issues.append("El campo contacto.linkedin difiere entre ES y EN.")

    for edu in cv_en.educacion:
        if "presente" in edu.fecha_fin.lower():
            issues.append("cv_master_en.json contiene 'presente' sin traducir en educación.")
            break
    for exp in cv_en.experiencia:
        if "presente" in exp.fecha_fin.lower():
            issues.append("cv_master_en.json contiene 'presente' sin traducir en experiencia.")
            break

    return {
        "both_present": True,
        "is_consistent": len(issues) == 0,
        "issues": issues,
    }


def audit_cv_profile(lang: str = "es") -> Dict[str, Any]:
    """Audita el CV con heurísticas ATS locales y enriquecimiento opcional con Gemini."""
    normalized_lang = "en" if str(lang).lower() == "en" else "es"
    cv = _load_cv_safe(normalized_lang)
    if cv is None:
        raise FileNotFoundError(f"No se encontró data/cv_master_{normalized_lang}.json")

    cv_es = cv if normalized_lang == "es" else _load_cv_safe("es")
    cv_en = cv if normalized_lang == "en" else _load_cv_safe("en")
    consistency = _check_es_en_consistency(cv_es, cv_en)

    bullets = [ach.strip() for exp in cv.experiencia for ach in exp.logros if ach.strip()]
    total_bullets = len(bullets)

    strong_verbs = _STRONG_ACTION_VERBS_EN if normalized_lang == "en" else _STRONG_ACTION_VERBS_ES
    strong_count = 0
    weak_bullets = 0
    metrics_count = 0

    for bullet in bullets:
        first_word = re.sub(r"[^\wáéíóúñü]", "", bullet.split()[0].lower()) if bullet.split() else ""
        if first_word in strong_verbs:
            strong_count += 1
        lower_bullet = bullet.lower()
        if any(phrase in lower_bullet for phrase in _WEAK_PHRASES):
            weak_bullets += 1
        if _METRIC_PATTERN.search(bullet):
            metrics_count += 1

    action_verbs_ratio = round(strong_count / total_bullets, 2) if total_bullets else 0.0
    metrics_ratio = (metrics_count / total_bullets) if total_bullets else 0.0

    has_github = bool(cv.contacto.github and cv.contacto.github.strip())
    has_linkedin = bool(cv.contacto.linkedin and cv.contacto.linkedin.strip())

    findings: List[str] = []
    proposals: List[str] = []

    score = 45
    if 30 <= len(cv.resumen.split()) <= 90:
        score += 12
    else:
        findings.append("El resumen profesional está fuera del rango óptimo ATS (30-90 palabras).")
        proposals.append("Ajustar el resumen a 3-4 líneas con propuesta de valor y stack clave.")

    score += int(round(action_verbs_ratio * 18))
    if action_verbs_ratio < 0.75:
        findings.append(f"Solo el {int(action_verbs_ratio * 100)}% de logros inicia con verbo de acción fuerte.")
        proposals.append("Reemplazar inicios sustantivos o pasivos por verbos de impacto en pasado/acción directa.")

    if weak_bullets > 0:
        score -= min(10, weak_bullets * 3)
        findings.append(f"Se detectaron {weak_bullets} viñetas con redacción pasiva ('responsable de', 'participación en').")
        proposals.append("Transformar frases pasivas a verbos de autoría ('Lideré', 'Implementé', 'Spearheaded').")

    score += int(round(min(1.0, metrics_ratio * 1.5) * 15))
    if metrics_count < max(3, total_bullets // 3):
        findings.append(f"Solo {metrics_count} de {total_bullets} logros incluyen métricas cuantificables explícitas.")
        proposals.append("Agregar métricas de impacto (%, ahorro en horas, volumen procesado) en cada experiencia.")

    if has_linkedin:
        score += 5
    else:
        findings.append("Falta el enlace de LinkedIn en el bloque de contacto.")
        proposals.append("Incluir URL de LinkedIn en contacto.")

    if has_github:
        score += 5
    else:
        findings.append("Falta el enlace de GitHub en el bloque de contacto.")
        proposals.append("Agregar github.com/usuario en contacto para respaldar portafolio técnico.")

    if consistency.get("is_consistent"):
        score += 5
    else:
        for issue in consistency.get("issues", []):
            findings.append(issue)
        proposals.append("Sincronizar estructura y fechas entre cv_master_es.json y cv_master_en.json.")

    ats_score = max(0, min(100, score))
    source = "local_heuristic"

    # Enriquecimiento opcional con Gemini solo si hay API key configurada
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            client = genai.Client(api_key=api_key)
            audit_prompt = (
                f"Eres auditor ATS senior. Evalúa brevemente este CV ({normalized_lang.upper()}) y entrega "
                "máximo 2 propuestas concretas en JSON {\"proposals\": [\"...\", \"...\"]}. "
                f"Título: {cv.titulo_profesional}. Resumen: {cv.resumen}."
            )
            resp = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=audit_prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            clean_text = sanitize_gemini_text(resp)
            if clean_text:
                parsed = json.loads(clean_text)
                extra_props = parsed.get("proposals", [])
                if isinstance(extra_props, list):
                    for prop in extra_props[:2]:
                        if isinstance(prop, str) and prop.strip() and prop.strip() not in proposals:
                            proposals.append(prop.strip())
                    source = "local_heuristic+gemini"
        except Exception:
            # Fallback limpio al análisis heurístico local
            pass

    if not findings:
        findings.append("Estructura ATS sólida, secciones completas y enlaces profesionales presentes.")

    result = AuditResult(
        lang=normalized_lang,
        ats_score=ats_score,
        metrics_count=metrics_count,
        action_verbs_ratio=action_verbs_ratio,
        has_github=has_github,
        has_linkedin=has_linkedin,
        es_en_consistency=consistency,
        findings=findings,
        proposals=proposals,
        source=source,
    )
    return result.model_dump()


if __name__ == "__main__":
    validated = run_translation()
    if validated:
        print("[+] Traducción y optimización exitosa para:")
        print(f"    Nombre: {validated.nombre}")
        print(f"    Título: {validated.titulo_profesional}")
        print(f"    Resumen (EN): {validated.resumen[:100]}...")
    else:
        print("[-] Fallo en el script de traducción.")
