from __future__ import annotations

import re
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image
from pypdf.errors import PdfReadError

from paperlark.core.storage import write_once
from paperlark.pipeline.formats.image import PHOTO_EXTENSIONS
from paperlark.pipeline.formats import image, pdf, text
from paperlark.pipeline.ingest import PipelineContext, StepResult
from paperlark.pipeline.original import read_archived_original, read_regular_file

STEP = "extract_technical_data"


def extract_technical(context: PipelineContext) -> StepResult:
    content = read_archived_original(context)
    validation, original = context.validation, context.original
    assert validation is not None and original is not None
    assert context.upload is not None and context.data_dir is not None
    digest = original.sha256 or ""
    relative = original.archive_path or ""
    try:
        if validation.format in {format.lower() for format in PHOTO_EXTENSIONS}:
            metadata, preview = image.extract_technical(content)
            extension = ".jpg"
        elif validation.format == "pdf":
            metadata, preview = pdf.extract_technical(content)
            extension = ".jpg"
        elif validation.format in {"text", "html"}:
            metadata, preview = text.extract_technical(content, context.upload.original_filename)
            extension = ".txt"
        else:
            return StepResult(
                STEP, "failed", error_code="technical_format_not_supported",
                message="Technical extraction for this format is not implemented yet.",
            )
    except (
        PdfReadError, pdfium.PdfiumError, ValueError, SyntaxError, KeyError, TypeError, RecursionError,
        Image.DecompressionBombError, Image.DecompressionBombWarning,
    ):
        raise ValueError("Could not read technical metadata or generate the preview") from None
    path = Path(relative).with_name(f"{digest}.technical-preview{extension}")
    write_once(context.data_dir / path, preview)
    return StepResult(
        STEP, "succeeded", technical_data=metadata, preview_path=str(path),
    )


def read_preview(data_dir: Path, original: StepResult, technical: StepResult) -> tuple[bytes, str]:
    digest = original.sha256 or ""
    path = technical.preview_path or ""
    if (
        original.status != "succeeded" or technical.status != "succeeded"
        or re.fullmatch(r"[a-f0-9]{64}", digest) is None
        or path not in {
            f"archive/{digest[:2]}/{digest}.technical-preview.jpg",
            f"archive/{digest[:2]}/{digest}.technical-preview.txt",
        }
    ):
        raise ValueError("Invalid preview reference")
    return (
        read_regular_file(data_dir / path, 8 * 1024 * 1024),
        "image/jpeg" if path.endswith(".jpg") else "text/plain",
    )
