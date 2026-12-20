"""Corpus sintético del piloto de retrieval: contratos, anexos y fichas.

Los documentos son realistas y deliberadamente parecidos entre sí: hay una propuesta
alternativa con cifras distintas a las del contrato vigente, una cláusula con excepción en
otra página y datos que solo se responden cruzando dos archivos. Se generan en el momento
(no se versionan binarios) y son deterministas byte a byte.

Todo el texto es ASCII a propósito: el generador de PDF escribe literales de una sola línea
con Helvetica y así el texto extraído coincide exactamente con el del dataset.
"""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Literal

from docx import Document

KIND = Literal["pdf", "docx"]


@dataclass(frozen=True)
class CorpusDoc:
    """Un documento del corpus: PDF con una página por elemento o DOCX por párrafo."""

    source: str
    version: str
    kind: KIND
    pages: tuple[str, ...] = ()
    paragraphs: tuple[str, ...] = ()

    def text(self) -> str:
        """Texto plano del documento, tal como lo genera el corpus (para validar etiquetas)."""
        return "\n".join(self.pages if self.kind == "pdf" else self.paragraphs)


CORPUS: tuple[CorpusDoc, ...] = (
    CorpusDoc(
        source="contrato_servicio.pdf",
        version="vigente_2026",
        kind="pdf",
        pages=(
            "Contrato de mantenimiento de equipos. Proveedor: Talleres Meridiano SRL. "
            "Cliente: Laboratorio Andes SA. Vigencia: desde el 1 de marzo de 2026 hasta el "
            "28 de febrero de 2027. Firmado en la ciudad de Cordoba.",
            "Articulo 4. Plazo de respuesta. El proveedor atiende los pedidos de servicio "
            "urgente en un plazo maximo de 48 horas corridas contadas desde la notificacion "
            "del cliente.",
            "Articulo 5. Excepciones al plazo. Quedan fuera del plazo del articulo 4 las "
            "reparaciones que necesiten repuestos importados. En ese caso el plazo se extiende "
            "a 15 dias habiles y la demora debe informarse por escrito.",
            "Articulo 9. Penalidad por demora. Se descuenta el 2 por ciento del abono mensual "
            "por cada dia de demora, con un tope del 20 por ciento del abono.",
            "Articulo 12. Repuestos incluidos. El abono cubre filtros, juntas y correas. Los "
            "modulos de potencia y las bombas de vacio se facturan aparte segun el anexo de "
            "precios vigente.",
            "Articulo 15. Confidencialidad. El proveedor no puede divulgar los resultados de "
            "los ensayos. La obligacion sigue vigente durante 5 anos despues de la baja del "
            "contrato.",
            "Articulo 18. Rescision. Cualquiera de las partes puede rescindir el contrato con "
            "un aviso escrito de 60 dias.",
            "Articulo 18 bis. Rescision por incumplimiento. Si hay incumplimiento grave, la "
            "rescision opera de inmediato y alcanza con una intimacion escrita previa.",
            "Articulo 21. Jurisdiccion. Las partes se someten a los tribunales ordinarios de "
            "la ciudad de Cordoba. Se aplica el reglamento de arbitraje del centro CEA-2024.",
        ),
    ),
    CorpusDoc(
        source="anexo_precios.docx",
        version="vigente_2026",
        kind="docx",
        paragraphs=(
            "Anexo I de precios. Vigente desde el 1 de marzo de 2026. Importes en pesos, sin IVA.",
            "SKU-4471 Filtro de sedimentos: 18.400 pesos por unidad.",
            "SKU-4472 Junta de viton: 6.250 pesos por unidad.",
            "SKU-4480 Bomba de vacio VX-9: 412.000 pesos por unidad, con instalacion incluida.",
            "SKU-4491 Modulo de potencia MP-3: 1.180.000 pesos por unidad. Plazo de entrega "
            "30 dias.",
            "SKU-4502 Correa dentada: 9.900 pesos. Se recomienda reemplazarla cada 12 meses.",
            "Los precios se actualizan por indice trimestral. La primera actualizacion se aplica "
            "el 1 de junio de 2026.",
        ),
    ),
    CorpusDoc(
        source="propuesta_alternativa.pdf",
        version="propuesta_delta_2026",
        kind="pdf",
        pages=(
            "Propuesta alternativa de Servicios Delta SRL. Documento de trabajo: no reemplaza "
            "al contrato vigente.",
            "Plazo de respuesta propuesto: 24 horas para los equipos criticos y 72 horas para "
            "el resto del inventario.",
            "Excepcion propuesta al plazo: los repuestos con mas de 30 dias de importacion no "
            "computan para el plazo de respuesta.",
            "Penalidad propuesta: 1,5 por ciento del abono por cada dia de demora, sin tope.",
            "Abono mensual propuesto: 3.480.000 pesos por los 14 equipos del inventario.",
            "Vigencia propuesta: 12 meses con renovacion automatica por otros 12 meses.",
        ),
    ),
    CorpusDoc(
        source="politica_garantia.docx",
        version="vigente_2026",
        kind="docx",
        paragraphs=(
            "Politica de garantia de equipos nuevos. La garantia cubre 24 meses desde la puesta "
            "en marcha y nunca menos de 18 meses desde la entrega del equipo.",
            "El alcance incluye mano de obra y repuestos originales en las instalaciones del "
            "cliente.",
            "La garantia empieza con la puesta en marcha certificada por un tecnico habilitado "
            "del proveedor.",
            "El servicio tecnico atiende de lunes a viernes de 9 a 18 horas en la sede de "
            "Cordoba.",
            "Las visitas de diagnostico se agendan dentro de los 5 dias habiles siguientes al "
            "reclamo.",
            "Cada intervencion genera un informe con el diagnostico y las piezas utilizadas.",
            "El cliente debe informar el numero de serie, la fecha de la falla y una "
            "descripcion del sintoma.",
            "Los equipos en alquiler tienen garantia de 12 meses contados desde la firma del "
            "comodato.",
            "El traslado del equipo al taller se cotiza por separado y no forma parte del "
            "servicio incluido.",
            "Exclusiones. La garantia no cubre danos por humedad, instalacion electrica "
            "deficiente ni uso con insumos no homologados.",
            "Los equipos reparados conservan la garantia original. Las piezas reemplazadas "
            "tienen garantia de 6 meses.",
            "Los reclamos se reciben hasta 10 dias habiles despues de detectada la falla.",
            "La garantia se transfiere al comprador si la venta se notifica por escrito.",
        ),
    ),
    CorpusDoc(
        source="ficha_tecnica.pdf",
        version="ficha_rev3",
        kind="pdf",
        pages=(
            "Ficha tecnica del espectrometro de emision optica modelo LX-220. Revision 3. "
            "Emitida el 4 de febrero de 2026.",
            "Rango de operacion: 190 a 1100 nanometros. Resolucion optica de 0,8 nanometros.",
            "Consumo electrico: 220 voltios, 50 hertz, 6 amperios. Requiere puesta a tierra "
            "menor a 4 ohmios.",
            "Mantenimiento: la calibracion anual es obligatoria y la realiza el servicio tecnico "
            "del proveedor.",
            "Excepcion de calibracion: si el equipo supera las 2000 horas de operacion por ano, "
            "la calibracion pasa a semestral.",
            "Peso 82 kilogramos. Temperatura de operacion entre 15 y 30 grados celsius. Humedad "
            "relativa menor al 70 por ciento.",
        ),
    ),
    CorpusDoc(
        source="acta_reunion.pdf",
        version="acta_2026_03",
        kind="pdf",
        pages=(
            "Acta de reunion del 12 de marzo de 2026. Participan Laboratorio Andes SA y Talleres "
            "Meridiano SRL.",
            "Se acuerda priorizar la atencion de los equipos LX-220 y VX-9. El resto del "
            "inventario queda en cola ordinaria.",
            "Se acuerda adelantar la calibracion anual del LX-220 a mayo de 2026 por la auditoria "
            "ISO.",
            "Queda pendiente definir el alcance del seguro de traslado. Se retoma en la reunion "
            "de abril.",
            "Asistentes: cuatro representantes del cliente y dos del proveedor. La proxima "
            "reunion se fija para el 16 de abril de 2026.",
        ),
    ),
)


def _escape_pdf(text: str) -> str:
    """Escapa los caracteres que rompen un literal de texto en PDF."""
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf_bytes(pages: tuple[str, ...]) -> bytes:
    """PDF mínimo (sin compresión) con una línea de texto por página."""
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    count = len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(count))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode())
    font_id = 3 + 2 * count
    for index, text in enumerate(pages):
        content_id = 4 + 2 * index
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode()
        )
        stream = f"BT /F1 10 Tf 40 800 Td ({_escape_pdf(text)}) Tj ET".encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF"
    ).encode()
    return bytes(out)


def _docx_bytes(paragraphs: tuple[str, ...]) -> bytes:
    """DOCX con un párrafo por elemento."""
    document = Document()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_corpus(dest: Path) -> dict[str, Path]:
    """Escribe el corpus en `dest` y devuelve el path de cada fuente."""
    dest.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for document in CORPUS:
        path = dest / document.source
        if document.kind == "pdf":
            path.write_bytes(_pdf_bytes(document.pages))
        else:
            path.write_bytes(_docx_bytes(document.paragraphs))
        paths[document.source] = path
    return paths
