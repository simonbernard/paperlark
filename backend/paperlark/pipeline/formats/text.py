from __future__ import annotations

import re
from email import policy
from email.parser import BytesHeaderParser
from html.parser import HTMLParser
from pathlib import Path

from paperlark.pipeline.formats.base import (
    Extracted, Format, Identification, Technical, recognized, rejected,
)
from paperlark.pipeline.types import Page

TEXT_PREVIEW_CHARACTERS = 4000


def decode(content: bytes) -> tuple[str, str]:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    else:
        encoding = "utf-8-sig" if content.startswith(b"\xef\xbb\xbf") else "utf-8"
    return content.decode(encoding), encoding


def validate(content: bytes) -> Identification:
    try:
        text, encoding = decode(content)
    except UnicodeError:
        return rejected("unsupported_format", "Unrecognized binary format or unsupported text encoding.")
    if not text.strip():
        return rejected("empty_document", "Text document contains no visible content.")
    if any(ord(char) < 32 and char not in "\t\n\r\f" for char in text):
        return rejected("unsupported_format", "Binary content is not a supported text document.")
    header_text = text[:64 * 1024]
    headers = BytesHeaderParser(policy=policy.default).parsebytes(header_text.encode("utf-8"))
    if (
        ("from" in headers and any(key in headers for key in ("to", "subject", "date")))
        or ("mime-version" in headers and "content-type" in headers)
        or header_text.startswith("From ") and "\nFrom:" in header_text
    ):
        return rejected("unsupported_email", "Email and attachment imports are not supported.", "email", "message/rfc822")
    if re.match(r"\s*(?:<!doctype\s+html\b|<html\b|<head\b|<body\b)", text, re.IGNORECASE):
        return recognized("html", "text/html", f"{encoding} HTML; no scripts or external resources were executed.")
    if text.lstrip().startswith("<?xml"):
        return rejected("unsupported_format", "XML invoice recognition is not enabled.", "xml", "application/xml")
    return recognized(
        "text", "text/plain",
        f"{encoding} text; TXT, Markdown and CSV are not reliably distinguishable by content alone.",
    )


def technical(content: bytes, filename: str) -> Technical:
    text, encoding = decode(content)
    crlf = text.count("\r\n")
    metadata: dict[str, object] = {
        "encoding": encoding,
        "character_count": len(text),
        "line_count": len(text.splitlines()),
        "line_endings": [
            name for name, count in (
                ("CRLF", crlf), ("LF", text.count("\n") - crlf),
                ("CR", text.count("\r") - crlf),
            ) if count
        ],
        "trailing_newline": text.endswith(("\r", "\n")),
        "preview_truncated": len(text) > TEXT_PREVIEW_CHARACTERS,
    }
    extension = Path(filename).suffix.lower()
    if extension:
        metadata["extension_hint"] = extension
    return Technical(metadata, text[:TEXT_PREVIEW_CHARACTERS].encode("utf-8"), ".txt")


class HtmlText(HTMLParser):
    """Collect visible text; nothing is executed or fetched."""

    HIDDEN = {"script", "style", "template", "noscript"}
    BLOCKS = {
        "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
        "figcaption", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr",
        "li", "main", "nav", "ol", "p", "pre", "section", "table", "td", "th", "title",
        "tr", "ul",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.HIDDEN:
            self.hidden += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)

    def text(self) -> str:
        lines = (" ".join(line.split()) for line in "".join(self.parts).splitlines())
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def normalized(content: bytes) -> str:
    text, _encoding = decode(content)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def plain_content(content: bytes) -> Extracted:
    return Extracted((Page(1, normalized(content), "plain"),))


def html_content(content: bytes) -> Extracted:
    parser = HtmlText()
    parser.feed(normalized(content))
    parser.close()
    return Extracted((Page(1, parser.text(), "html"),))


PLAIN = Format("text", ".txt", technical, plain_content)
HTML = Format("html", ".html", technical, html_content)
