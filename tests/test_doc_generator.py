"""Pruebas unitarias para subagent_doc_generator.py."""

from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

from docx import Document

from subagent_doc_generator import generate_document_from_json


def _extract_docx_xml_and_text(docx_path: Path) -> tuple[str, str]:
    with ZipFile(docx_path, "r") as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")
    doc = Document(str(docx_path))
    full_text = "\n".join(p.text for p in doc.paragraphs)
    return doc_xml + "\n" + rels_xml, full_text


def test_generate_docx_es_includes_github_hyperlink(
    tmp_path: Path, sample_cv_es_dict: dict
) -> None:
    json_path = tmp_path / "cv_es.json"
    out_docx = tmp_path / "cv_es.docx"
    json_path.write_text(json.dumps(sample_cv_es_dict, ensure_ascii=False), encoding="utf-8")

    ok = generate_document_from_json(str(json_path), str(out_docx), lang="es")
    assert ok is True
    assert out_docx.exists()

    xml_bundle, full_text = _extract_docx_xml_and_text(out_docx)
    assert "https://github.com/fredy-camargo" in xml_bundle
    assert "<w:hyperlink" in xml_bundle
    assert "2024-07 a presente" in full_text


def test_generate_docx_en_normalizes_dates_and_excludes_spanish_presente(
    tmp_path: Path, sample_cv_en_dict: dict
) -> None:
    # Forzar un caso donde fecha_fin llegara como 'presente' para probar normalización en EN
    sample_cv_en_dict["educacion"][0]["fecha_fin"] = "presente"

    json_path = tmp_path / "cv_en.json"
    out_docx = tmp_path / "cv_en.docx"
    json_path.write_text(json.dumps(sample_cv_en_dict, ensure_ascii=False), encoding="utf-8")

    ok = generate_document_from_json(str(json_path), str(out_docx), lang="en")
    assert ok is True
    assert out_docx.exists()

    xml_bundle, full_text = _extract_docx_xml_and_text(out_docx)
    assert "https://github.com/fredy-camargo" in xml_bundle

    # Extraer específicamente el bloque de Education
    edu_section_idx = full_text.find("EDUCATION")
    assert edu_section_idx != -1
    skills_section_idx = full_text.find("SKILLS")
    edu_text = full_text[edu_section_idx:skills_section_idx]

    assert "presente" not in full_text.lower()
    assert " a " not in edu_text
    assert "2024-07 - present" in edu_text
