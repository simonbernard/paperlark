from __future__ import annotations

import io
import math
from threading import Lock

import pypdfium2 as pdfium
from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError

from paperlark.core.config import Settings
from paperlark.pipeline.formats import (
    PREVIEW_SIZE, VISION_SIZE, jpeg_preview, recognized, rejected,
)
from paperlark.pipeline.ingest import StepResult
from paperlark.pipeline.vision import vision_page

MAX_PDF_PAGES = 200
PDFIUM_LOCK = Lock()


def validate(content: bytes) -> StepResult:
    try:
        reader = PdfReader(io.BytesIO(content), strict=True)
        count = len(reader.pages)
        if count == 0:
            return rejected("empty_document", "PDF contains no pages.", "pdf", "application/pdf")
        if count > MAX_PDF_PAGES:
            return rejected("page_limit", "PDF exceeds the 200-page limit.", "pdf", "application/pdf")
    except FileNotDecryptedError:
        return rejected("encrypted_file", "PDF requires a password to read.", "pdf", "application/pdf")
    except (PdfReadError, ValueError, KeyError, TypeError, RecursionError):
        return rejected("invalid_pdf", "PDF structure is damaged or invalid.", "pdf", "application/pdf")
    return recognized(
        "pdf", "application/pdf",
        "PDF structure checked; text and embedded invoice extraction follow later.",
    )


def extract_technical(content: bytes) -> tuple[dict[str, object], bytes]:
    reader = PdfReader(io.BytesIO(content), strict=True)
    count = len(reader.pages)
    if not 1 <= count <= MAX_PDF_PAGES:
        raise ValueError("PDF page count is outside the supported limits")
    pages = []
    for page in reader.pages:
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        if not all(math.isfinite(value) and value > 0 for value in (width, height)):
            raise ValueError("PDF contains invalid page dimensions")
        pages.append({
            "width_points": width,
            "height_points": height,
            "rotation": page.rotation,
        })
    metadata: dict[str, object] = {"page_count": count, "pages": pages, "preview_page": 1}
    document_info = reader.metadata
    if document_info is not None:
        metadata["embedded"] = {
            key: value[:4000]
            for key, pdf_key in (
                ("title", "/Title"), ("author", "/Author"), ("subject", "/Subject"),
                ("creator", "/Creator"), ("producer", "/Producer"),
                ("created_at_pdf", "/CreationDate"), ("modified_at_pdf", "/ModDate"),
            )
            if isinstance(value := document_info.get(pdf_key), str)
        }
    # PDFium calls must not overlap between API request threads.
    with PDFIUM_LOCK, pdfium.PdfDocument(content) as document:
        page = document[0]
        try:
            preview = render_page(page, PREVIEW_SIZE, 2.0)
        finally:
            page.close()
    return metadata, preview


def render_page(page: pdfium.PdfPage, size: int, max_scale: float) -> bytes:
    width, height = page.get_size()
    if not all(math.isfinite(value) and value > 0 for value in (width, height)):
        raise ValueError("PDF page has invalid dimensions")
    bitmap = page.render(scale=min(max_scale, size / width, size / height))
    try:
        with bitmap.to_pil() as image:
            return jpeg_preview(image, size)
    finally:
        bitmap.close()


def extract_content(content: bytes, settings: Settings | None) -> list[dict[str, object]]:
    """Use each page's text layer; send pages without one to the vision model."""
    pages: list[dict[str, object]] = []
    scanned: list[tuple[int, bytes]] = []
    with PDFIUM_LOCK, pdfium.PdfDocument(content) as document:
        if not 1 <= len(document) <= MAX_PDF_PAGES:
            raise ValueError("PDF page count is outside the supported limits")
        for index in range(len(document)):
            page = document[index]
            try:
                textpage = page.get_textpage()
                try:
                    text = textpage.get_text_range()
                finally:
                    textpage.close()
                if text.strip():
                    pages.append({"page": index + 1, "text": text, "source": "text_layer"})
                else:
                    scanned.append((index + 1, render_page(page, VISION_SIZE, 4.0)))
            finally:
                page.close()
    if scanned and settings is None:
        raise ValueError("Pages without a text layer require a vision model")
    # Model calls run outside the PDFium lock so other requests are not blocked.
    for number, jpeg in scanned:
        assert settings is not None
        pages.append(vision_page(settings, number, jpeg))
    return sorted(pages, key=lambda page: int(str(page["page"])))
