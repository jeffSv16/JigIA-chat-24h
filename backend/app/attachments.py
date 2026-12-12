"""PDF vira texto. Foto fica só nesta mensagem, para o modelo que enxerga."""

import base64
import binascii
import io
from dataclasses import dataclass

from pypdf import PdfReader

from app.models import IncomingAttachment, IncomingMessage

MAX_FILES = 4
MAX_IMAGES = 3
MAX_PDFS = 2
MAX_BYTES = 4 * 1024 * 1024
MAX_PDF_CHARS = 14_000
MAX_PDF_PAGES = 15


class AttachmentError(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class VisionImage:
    media_type: str
    data_base64: str

    @property
    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{self.data_base64}"


@dataclass(frozen=True)
class PreparedTurn:
    display: str
    extra: str
    images: list[VisionImage]


def _decode(raw: str) -> bytes:
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AttachmentError("Não consegui ler um dos arquivos.") from exc


def _kind(data: bytes) -> str:
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    raise AttachmentError("Só aceito PDF e foto (JPG, PNG, WEBP ou GIF).")


def _pdf_text(data: bytes, name: str) -> str:
    try:
        reader = PdfReader(stream=io.BytesIO(data))
    except Exception as exc:
        raise AttachmentError(f"Não consegui abrir o PDF {name}.") from exc
    pages: list[str] = []
    for page in reader.pages[:MAX_PDF_PAGES]:
        pages.append(page.extract_text() or "")
    text = "\n\n".join(part.strip() for part in pages if part.strip()).strip()
    if not text:
        text = "Este PDF não tem texto selecionável. Pode ser um scan."
    elif len(text) > MAX_PDF_CHARS:
        text = text[:MAX_PDF_CHARS].rstrip() + "\n[…o restante do PDF foi cortado]"
    return f"[Arquivo {name}]\n{text}"


def prepare_attachments(body: IncomingMessage) -> PreparedTurn:
    if len(body.attachments) > MAX_FILES:
        raise AttachmentError("Dá para enviar até 4 arquivos por mensagem.")

    extras: list[str] = []
    images: list[VisionImage] = []
    names: list[str] = []
    pdfs = 0

    for attachment in body.attachments:
        data = _decode(attachment.data_base64)
        if not data or len(data) > MAX_BYTES:
            raise AttachmentError("Cada arquivo precisa ter até 4 MB.")
        kind = _kind(data)
        name = attachment.name.strip() or "arquivo"
        names.append(name)
        if kind == "application/pdf":
            pdfs += 1
            if pdfs > MAX_PDFS:
                raise AttachmentError("Dá para enviar até 2 PDFs por mensagem.")
            extras.append(_pdf_text(data, name))
            continue
        if len(images) >= MAX_IMAGES:
            raise AttachmentError("Dá para enviar até 3 fotos por mensagem.")
        images.append(VisionImage(media_type=kind, data_base64=attachment.data_base64))

    display = body.message or "Anexo: " + ", ".join(names)
    return PreparedTurn(display=display, extra="\n\n".join(extras), images=images)
