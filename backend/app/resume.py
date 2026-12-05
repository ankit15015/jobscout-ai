"""Validate an uploaded resume and turn it into a provider-neutral ResumeInput.

PDFs are passed to the AI as-is (Gemini and Claude both read layout, tables and columns).
DOCX and TXT are converted to plain text here.
"""
import io
from dataclasses import dataclass
from typing import Literal

from docx import Document

MAX_BYTES = 5 * 1024 * 1024  # 5 MB

PDF_TYPES = {"application/pdf"}
DOCX_TYPES = {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
TEXT_TYPES = {"text/plain"}


class ResumeError(ValueError):
    pass


@dataclass
class ResumeInput:
    kind: Literal["pdf", "text"]
    pdf_bytes: bytes | None = None
    text: str | None = None


def _kind(filename: str, content_type: str | None) -> str:
    name = (filename or "").lower()
    if content_type in PDF_TYPES or name.endswith(".pdf"):
        return "pdf"
    if content_type in DOCX_TYPES or name.endswith(".docx"):
        return "docx"
    if content_type in TEXT_TYPES or name.endswith(".txt"):
        return "txt"
    raise ResumeError("Unsupported file type. Please upload a PDF, DOCX or TXT resume.")


def _docx_text(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def load_resume(filename: str, content_type: str | None, data: bytes) -> ResumeInput:
    if not data:
        raise ResumeError("The uploaded file is empty.")
    if len(data) > MAX_BYTES:
        raise ResumeError("Resume is larger than 5 MB.")

    kind = _kind(filename, content_type)
    if kind == "pdf":
        if not data.startswith(b"%PDF"):
            raise ResumeError("That file does not look like a valid PDF.")
        return ResumeInput(kind="pdf", pdf_bytes=data)

    if kind == "docx":
        try:
            text = _docx_text(data)
        except Exception as exc:  # corrupt / not really a docx
            raise ResumeError("Could not read that DOCX file.") from exc
    else:
        text = data.decode("utf-8", errors="replace")

    if len(text.strip()) < 50:
        raise ResumeError("Could not find enough text in the resume.")
    return ResumeInput(kind="text", text=text)
