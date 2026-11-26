"""Tests del export DOCX: contenido, ids, vencimiento y nombre sugerido."""

import os
import time
import uuid

import pytest
from docx import Document

from persistence.docx_export import cleanup_expired, export_docx, resolve_docx, suggested_filename
from schemas import DocumentModel

DOC = DocumentModel.model_validate(
    {
        "title": "Informe del cielo",
        "objective": "Explicar por qué el cielo es azul.",
        "sections": [
            {"title": "Hallazgos", "paragraphs": [{"text": "Uno."}, {"text": "Dos."}]},
            {"title": "Conclusión", "paragraphs": [{"text": "Fin."}]},
        ],
    }
)


def _age(path, hours: float) -> None:
    old = time.time() - hours * 3600
    os.utime(path, (old, old))


async def test_export_writes_readable_docx(tmp_path):
    document_id = await export_docx(DOC, tmp_path / "docx")
    uuid.UUID(document_id)
    path = resolve_docx(document_id, tmp_path / "docx", 72)
    assert path is not None
    assert not list((tmp_path / "docx").glob("*.tmp"))

    styles = [(p.style.name, p.text) for p in Document(str(path)).paragraphs]
    assert ("Heading 1", "Informe del cielo") in styles
    assert ("Heading 2", "Objetivo") in styles
    assert ("Normal", "Explicar por qué el cielo es azul.") in styles
    assert ("Heading 2", "Hallazgos") in styles
    assert ("Normal", "Dos.") in styles
    assert ("Heading 2", "Conclusión") in styles


@pytest.mark.parametrize("bad", ["../etc/passwd", "no-es-uuid", "", "..\\x"])
def test_resolve_rejects_invalid_ids(tmp_path, bad):
    with pytest.raises(ValueError):
        resolve_docx(bad, tmp_path, 72)


def test_resolve_missing_returns_none(tmp_path):
    assert resolve_docx(str(uuid.uuid4()), tmp_path, 72) is None


async def test_expired_is_none_and_cleanup_removes_it(tmp_path):
    old_id = await export_docx(DOC, tmp_path)
    new_id = await export_docx(DOC, tmp_path)
    _age(tmp_path / f"{old_id}.docx", 100)
    assert resolve_docx(old_id, tmp_path, 72) is None
    assert resolve_docx(new_id, tmp_path, 72) is not None
    assert cleanup_expired(tmp_path, 72) == 1
    assert not (tmp_path / f"{old_id}.docx").exists()
    assert (tmp_path / f"{new_id}.docx").exists()
    assert cleanup_expired(tmp_path / "no_existe", 72) == 0


def test_suggested_filename_sanitizes():
    name = suggested_filename("../../Informe: ¿Cielo azul?\\x/y")
    assert name.endswith(".docx")
    assert "/" not in name and "\\" not in name and ".." not in name
    assert suggested_filename("???") == "informe.docx"
    assert len(suggested_filename("a" * 500)) <= 85


async def test_export_with_fixed_id_overwrites_and_cleanup_removes_tmp(tmp_path):
    fixed = str(uuid.uuid4())
    assert await export_docx(DOC, tmp_path, fixed) == fixed
    assert await export_docx(DOC, tmp_path, fixed) == fixed
    assert [p.name for p in tmp_path.glob("*")] == [f"{fixed}.docx"]
    with pytest.raises(ValueError):
        await export_docx(DOC, tmp_path, "../x")
    tmp = tmp_path / "x.docx.tmp"
    tmp.write_bytes(b"x")
    _age(tmp, 100)
    assert cleanup_expired(tmp_path, 72) == 1 and not tmp.exists()
