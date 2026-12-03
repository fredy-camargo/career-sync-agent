import os
import json
from datetime import datetime
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from models import CVMaster
from harness import DATA_DIR, DOCS_DIR, log_info, load_agent_memory, save_agent_memory


def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for margin, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{margin}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)


def add_hyperlink(paragraph, url, text, color="2563EB", underline=True):
    """
    Inyecta un enlace hipervínculo funcional en un párrafo de python-docx.
    """
    part = paragraph.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )

    hyperlink = OxmlElement('w:hyperlink')
    hyperlink.set(qn('r:id'), r_id)

    new_run = OxmlElement('w:r')
    rPr = OxmlElement('w:rPr')

    if color:
        c = OxmlElement('w:color')
        c.set(qn('w:val'), color)
        rPr.append(c)

    if underline:
        u = OxmlElement('w:u')
        u.set(qn('w:val'), 'single')
        rPr.append(u)

    f = OxmlElement('w:rFonts')
    f.set(qn('w:ascii'), 'Arial')
    f.set(qn('w:hAnsi'), 'Arial')
    rPr.append(f)

    sz = OxmlElement('w:sz')
    sz.set(qn('w:val'), '19')  # 19 half-points = 9.5 pt
    rPr.append(sz)

    new_run.append(rPr)

    text_node = OxmlElement('w:t')
    text_node.text = text
    new_run.append(text_node)

    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)

    return hyperlink


def add_section_title(doc, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True

    run = p.add_run(text.upper())
    run.font.name = 'Arial'
    run.font.size = Pt(12)
    run.font.bold = True
    run.font.color.rgb = RGBColor(30, 41, 59)

    pPr = p._p.get_or_add_pPr()
    pBdr = OxmlElement('w:pBdr')
    bottom = OxmlElement('w:bottom')
    bottom.set(qn('w:val'), 'single')
    bottom.set(qn('w:sz'), '6')
    bottom.set(qn('w:space'), '1')
    bottom.set(qn('w:color'), '94A3B8')
    pBdr.append(bottom)
    pPr.append(pBdr)


def _normalize_url(raw_url: str) -> str:
    cleaned = raw_url.strip()
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    return "https://" + cleaned


def _format_date_range(start: str, end: str, lang: str) -> str:
    normalized_end = "present" if lang == "en" and end.strip().lower() == "presente" else end
    sep = " a " if lang == "es" else " - "
    return f"{start}{sep}{normalized_end}"


def _add_separator_run(paragraph, text: str = "  |  "):
    run = paragraph.add_run(text)
    run.font.name = 'Arial'
    run.font.size = Pt(9.5)
    run.font.color.rgb = RGBColor(100, 116, 139)
    return run


def generate_document_from_json(json_path: str, output_path: str, lang: str = "es"):
    mem = load_agent_memory("doc_generator")
    mem["status"] = "running"
    mem["last_execution"] = datetime.now().isoformat()
    save_agent_memory("doc_generator", mem)

    if not os.path.exists(json_path):
        print(f"[-] JSON no encontrado para generación: {json_path}")
        mem["status"] = "error"
        mem["context"]["known_issues"] = list(set(mem["context"]["known_issues"] + [f"JSON de origen no existe: {json_path}"]))
        save_agent_memory("doc_generator", mem)
        return False

    log_info(f"Generando documento Word en {lang.upper()} -> {output_path}...")

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    cv = CVMaster.model_validate(data)
    doc = Document()

    for section in doc.sections:
        section.top_margin = Inches(1)
        section.bottom_margin = Inches(1)
        section.left_margin = Inches(1)
        section.right_margin = Inches(1)

    # --- ENCABEZADO PLANO (Nombre y Contacto) ---
    p_name = doc.add_paragraph()
    p_name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_name.paragraph_format.space_after = Pt(2)
    run_name = p_name.add_run(cv.nombre)
    run_name.font.name = 'Arial'
    run_name.font.size = Pt(16)
    run_name.font.bold = True
    run_name.font.color.rgb = RGBColor(15, 23, 42)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_after = Pt(6)
    run_title = p_title.add_run(cv.titulo_profesional)
    run_title.font.name = 'Arial'
    run_title.font.size = Pt(11.5)
    run_title.font.italic = True
    run_title.font.color.rgb = RGBColor(71, 85, 105)

    p_contact = doc.add_paragraph()
    p_contact.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_contact.paragraph_format.space_after = Pt(12)

    # Email (clickable)
    add_hyperlink(p_contact, f"mailto:{cv.contacto.email}", cv.contacto.email, color="2563EB", underline=True)
    _add_separator_run(p_contact)
    _add_separator_run(p_contact, f"{cv.contacto.telefono}  |  {cv.contacto.ubicacion}  |  ")

    # LinkedIn (clickable)
    add_hyperlink(
        p_contact,
        _normalize_url(cv.contacto.linkedin),
        cv.contacto.linkedin,
        color="2563EB",
        underline=True,
    )

    # GitHub (clickable si está presente)
    if cv.contacto.github and cv.contacto.github.strip():
        _add_separator_run(p_contact)
        add_hyperlink(
            p_contact,
            _normalize_url(cv.contacto.github),
            cv.contacto.github.strip(),
            color="2563EB",
            underline=True,
        )

    # --- RESUMEN PROFESIONAL ---
    summary_title = "Resumen Profesional" if lang == "es" else "Professional Summary"
    add_section_title(doc, summary_title)

    p_summary = doc.add_paragraph()
    p_summary.paragraph_format.space_before = Pt(4)
    p_summary.paragraph_format.space_after = Pt(10)
    p_summary.paragraph_format.line_spacing = 1.15
    run_summary = p_summary.add_run(cv.resumen)
    run_summary.font.name = 'Arial'
    run_summary.font.size = Pt(10.5)
    run_summary.font.color.rgb = RGBColor(51, 65, 85)

    # --- EXPERIENCIA PROFESIONAL ---
    exp_title = "Experiencia Profesional" if lang == "es" else "Work Experience"
    add_section_title(doc, exp_title)

    for job in cv.experiencia:
        p_emp = doc.add_paragraph()
        p_emp.paragraph_format.space_before = Pt(6)
        p_emp.paragraph_format.space_after = Pt(1)
        p_emp.paragraph_format.keep_with_next = True
        run_emp = p_emp.add_run(job.empresa)
        run_emp.font.name = 'Arial'
        run_emp.font.size = Pt(11)
        run_emp.font.bold = True
        run_emp.font.color.rgb = RGBColor(15, 23, 42)

        p_cargo = doc.add_paragraph()
        p_cargo.paragraph_format.space_after = Pt(1)
        p_cargo.paragraph_format.keep_with_next = True
        run_cargo = p_cargo.add_run(job.cargo)
        run_cargo.font.name = 'Arial'
        run_cargo.font.size = Pt(10.5)
        run_cargo.font.bold = True
        run_cargo.font.italic = True
        run_cargo.font.color.rgb = RGBColor(51, 65, 85)

        p_fecha = doc.add_paragraph()
        p_fecha.paragraph_format.space_after = Pt(1)
        p_fecha.paragraph_format.keep_with_next = True
        date_str = _format_date_range(job.fecha_inicio, job.fecha_fin, lang)
        run_fecha = p_fecha.add_run(date_str)
        run_fecha.font.name = 'Arial'
        run_fecha.font.size = Pt(9.5)
        run_fecha.font.italic = True
        run_fecha.font.color.rgb = RGBColor(100, 116, 139)

        p_loc = doc.add_paragraph()
        p_loc.paragraph_format.space_after = Pt(4)
        p_loc.paragraph_format.keep_with_next = True
        run_loc = p_loc.add_run(job.ubicacion)
        run_loc.font.name = 'Arial'
        run_loc.font.size = Pt(9.5)
        run_loc.font.color.rgb = RGBColor(100, 116, 139)

        for achievement in job.logros:
            p_ach = doc.add_paragraph(style='List Bullet')
            p_ach.paragraph_format.space_after = Pt(3)
            p_ach.paragraph_format.line_spacing = 1.15
            run_ach = p_ach.add_run(achievement)
            run_ach.font.name = 'Arial'
            run_ach.font.size = Pt(10)
            run_ach.font.color.rgb = RGBColor(51, 65, 85)

    # --- FORMACIÓN ACADÉMICA ---
    edu_title = "Formación Académica" if lang == "es" else "Education"
    add_section_title(doc, edu_title)

    for edu in cv.educacion:
        p_inst = doc.add_paragraph()
        p_inst.paragraph_format.space_before = Pt(6)
        p_inst.paragraph_format.space_after = Pt(1)
        p_inst.paragraph_format.keep_with_next = True
        run_inst = p_inst.add_run(edu.institucion)
        run_inst.font.name = 'Arial'
        run_inst.font.size = Pt(11)
        run_inst.font.bold = True
        run_inst.font.color.rgb = RGBColor(15, 23, 42)

        p_degree = doc.add_paragraph()
        p_degree.paragraph_format.space_after = Pt(1)
        p_degree.paragraph_format.keep_with_next = True
        run_degree = p_degree.add_run(edu.titulo)
        run_degree.font.name = 'Arial'
        run_degree.font.size = Pt(10.5)
        run_degree.font.bold = True
        run_degree.font.italic = True
        run_degree.font.color.rgb = RGBColor(51, 65, 85)

        p_edu_date = doc.add_paragraph()
        p_edu_date.paragraph_format.space_after = Pt(4)
        p_edu_date.paragraph_format.keep_with_next = True
        edu_range = _format_date_range(edu.fecha_inicio, edu.fecha_fin, lang)
        edu_date_str = f"{edu_range}  |  {edu.ubicacion}"
        run_edu_date = p_edu_date.add_run(edu_date_str)
        run_edu_date.font.name = 'Arial'
        run_edu_date.font.size = Pt(9.5)
        run_edu_date.font.italic = True
        run_edu_date.font.color.rgb = RGBColor(100, 116, 139)

        if edu.detalles:
            for detail in edu.detalles:
                p_det = doc.add_paragraph(style='List Bullet')
                p_det.paragraph_format.space_after = Pt(2)
                run_det = p_det.add_run(detail)
                run_det.font.name = 'Arial'
                run_det.font.size = Pt(9.5)
                run_det.font.color.rgb = RGBColor(71, 85, 105)

    # --- COMPETENCIAS (Skills) ---
    skills_sec_title = "Competencias" if lang == "es" else "Skills"
    add_section_title(doc, skills_sec_title)

    for skill_cat in cv.skills:
        p_skill = doc.add_paragraph()
        p_skill.paragraph_format.space_before = Pt(4)
        p_skill.paragraph_format.space_after = Pt(4)
        p_skill.paragraph_format.line_spacing = 1.15

        run_cat = p_skill.add_run(f"{skill_cat.categoria}: ")
        run_cat.font.name = 'Arial'
        run_cat.font.size = Pt(10)
        run_cat.font.bold = True
        run_cat.font.color.rgb = RGBColor(15, 23, 42)

        run_skills = p_skill.add_run(", ".join(skill_cat.habilidades))
        run_skills.font.name = 'Arial'
        run_skills.font.size = Pt(10)
        run_skills.font.color.rgb = RGBColor(51, 65, 85)

    # --- IDIOMAS ---
    lang_title = "Idiomas" if lang == "es" else "Languages"
    add_section_title(doc, lang_title)

    p_lang = doc.add_paragraph()
    p_lang.paragraph_format.space_before = Pt(4)
    p_lang.paragraph_format.space_after = Pt(6)
    lang_items = [f"{lang_obj.nombre} ({lang_obj.nivel})" for lang_obj in cv.idiomas]
    run_langs = p_lang.add_run(", ".join(lang_items))
    run_langs.font.name = 'Arial'
    run_langs.font.size = Pt(10)
    run_langs.font.color.rgb = RGBColor(51, 65, 85)

    # --- CERTIFICACIONES ---
    if cv.certificaciones:
        cert_title = "Certificaciones y Cursos" if lang == "es" else "Certifications and Courses"
        add_section_title(doc, cert_title)

        for cert in cv.certificaciones:
            p_cert = doc.add_paragraph(style='List Bullet')
            p_cert.paragraph_format.space_after = Pt(2)
            run_cert = p_cert.add_run(f"{cert.nombre} - {cert.emisor} ({cert.fecha})")
            run_cert.font.name = 'Arial'
            run_cert.font.size = Pt(9.5)
            run_cert.font.color.rgb = RGBColor(51, 65, 85)

    try:
        out_dir = os.path.dirname(os.path.abspath(output_path))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        doc.save(output_path)
        log_info(f"Documento guardado exitosamente en: {output_path}")

        mem["status"] = "success"
        mem["context"]["optimizations_made"] = list(set(mem["context"]["optimizations_made"] + [
            f"Generación de plantilla Word optimizada ATS en {lang.upper()} en: {os.path.basename(output_path)}",
            "Márgenes de 1 pulgada y estructura ATS de datos personales y profesionales aplicada.",
        ]))
        mem["context"]["pending_improvements"] = []
        save_agent_memory("doc_generator", mem)
        return True
    except Exception as e:
        log_info(f"Error generando documento Word: {e}")
        mem["status"] = "error"
        mem["context"]["known_issues"] = list(set(mem["context"]["known_issues"] + [str(e)]))
        save_agent_memory("doc_generator", mem)
        return False


if __name__ == "__main__":
    generate_document_from_json(
        os.path.join(DATA_DIR, "cv_master_es.json"),
        os.path.join(DOCS_DIR, "HV_Fredy_Camargo_es.docx"),
        "es",
    )
    en_json = os.path.join(DATA_DIR, "cv_master_en.json")
    if os.path.exists(en_json):
        generate_document_from_json(
            en_json,
            os.path.join(DOCS_DIR, "HV_Fredy_Camargo_en.docx"),
            "en",
        )
    else:
        print("[INFO] cv_master_en.json no encontrado. No se generó la versión en inglés.")
