from __future__ import annotations

import io
import math
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Lock

import pypdfium2 as pdfium
from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError

from paperlark.pipeline.formats.base import (
    PREVIEW_SIZE, VISION_SIZE, Extracted, Format, Identification, Technical, jpeg_preview,
    recognized, rejected,
)
from paperlark.pipeline.types import Page

MAX_PDF_PAGES = 200
PDFIUM_LOCK = Lock()


def validate(content: bytes) -> Identification:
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


@contextmanager
def damaged() -> Iterator[None]:
    """pypdf reports some damaged structures as KeyError, TypeError, or deep recursion."""
    try:
        yield
    except (KeyError, TypeError, RecursionError) as exc:
        raise ValueError("PDF structure is damaged or invalid") from exc


def technical(content: bytes) -> Technical:
    with damaged():
        reader = PdfReader(io.BytesIO(content), strict=True)
        count = len(reader.pages)
        boxes = [
            (float(page.mediabox.width), float(page.mediabox.height), page.rotation)
            for page in reader.pages
        ]
        document_info = reader.metadata
        embedded = {} if document_info is None else {
            key: value[:4000]
            for key, pdf_key in (
                ("title", "/Title"), ("author", "/Author"), ("subject", "/Subject"),
                ("creator", "/Creator"), ("producer", "/Producer"),
                ("created_at_pdf", "/CreationDate"), ("modified_at_pdf", "/ModDate"),
            )
            if isinstance(value := document_info.get(pdf_key), str)
        }
    if not 1 <= count <= MAX_PDF_PAGES:
        raise ValueError("PDF page count is outside the supported limits")
    pages = []
    for width, height, rotation in boxes:
        if not all(math.isfinite(value) and value > 0 for value in (width, height)):
            raise ValueError("PDF contains invalid page dimensions")
        pages.append({"width_points": width, "height_points": height, "rotation": rotation})
    metadata: dict[str, object] = {"page_count": count, "pages": pages, "preview_page": 1}
    if document_info is not None:
        metadata["embedded"] = embedded
    # PDFium calls must not overlap between API request threads.
    with PDFIUM_LOCK, pdfium.PdfDocument(content) as document:
        page = document[0]
        try:
            preview = render_page(page, PREVIEW_SIZE, 2.0)
        finally:
            page.close()
    return Technical(metadata, preview, ".jpg")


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


def content(data: bytes) -> Extracted:
    """Each page's text layer; pages without one are rendered for a vision model."""
    pages: list[Page] = []
    scanned: list[tuple[int, bytes]] = []
    with PDFIUM_LOCK, pdfium.PdfDocument(data) as document:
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
                    pages.append(Page(index + 1, text, "text_layer"))
                else:
                    scanned.append((index + 1, render_page(page, VISION_SIZE, 4.0)))
            finally:
                page.close()
    return Extracted(tuple(pages), tuple(scanned))


FORMAT = Format("pdf", ".pdf", technical, content)
