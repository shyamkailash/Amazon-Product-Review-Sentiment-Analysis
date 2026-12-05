import os
import re
from typing import Any, Dict, List, Tuple

import pandas as pd
import pymupdf
from fastapi import HTTPException

from backend.bulk_analysis import (
    MAX_FILE_SIZE_BYTES,
    MAX_RECORDS,
    _run_ocr_on_png_bytes,
    _safe_cell_value,
    parse_tabular_file,
    sanitize_filename,
)

ALLOWED_AGENT_EXTENSIONS = {".csv", ".pdf"}
ALLOWED_AGENT_MIME_HINTS = {
    ".csv": {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain", "application/octet-stream", ""},
    ".pdf": {"application/pdf", "application/x-pdf", "application/octet-stream", ""},
}


def validate_agent_file(filename: str, content: bytes, content_type: str = "") -> Tuple[str, str]:
    """Validate uploaded CSV or PDF file extension, MIME hint, non-emptiness, and size."""
    safe_name = sanitize_filename(filename)
    _, ext = os.path.splitext(safe_name)
    ext = ext.lower()

    if ext not in ALLOWED_AGENT_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext or 'unknown'}'. Product Intelligence Agent accepts .csv and .pdf files.",
        )

    mime_lower = (content_type or "").split(";")[0].strip().lower()
    allowed_mimes = ALLOWED_AGENT_MIME_HINTS.get(ext, set())
    if mime_lower and mime_lower not in allowed_mimes:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid MIME type '{mime_lower}' for {ext} file.",
        )

    if not content or len(content) == 0:
        raise HTTPException(status_code=400, detail="The uploaded file is empty (0 bytes).")

    if len(content) > MAX_FILE_SIZE_BYTES:
        max_mb = MAX_FILE_SIZE_BYTES // (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"File size exceeds the {max_mb} MB limit.",
        )

    return safe_name, ext


def extract_csv_dataset(content: bytes) -> Dict[str, Any]:
    """Parse CSV bytes safely and return DataFrame plus preview rows."""
    df = parse_tabular_file(content, ".csv")
    columns = list(df.columns)
    preview_rows = [
        {col: _safe_cell_value(row[col]) for col in columns}
        for _, row in df.head(10).iterrows()
    ]
    return {
        "df": df,
        "columns": columns,
        "total_records": len(df),
        "preview_rows": preview_rows,
    }


def extract_pdf_pages(content: bytes) -> Dict[str, Any]:
    """
    Extract text per page from a PDF using PyMuPDF, falling back to OCR
    for scanned/image-only pages. Preserves page numbers and extraction method.
    """
    try:
        doc = pymupdf.open(stream=content, filetype="pdf")
    except Exception as err:
        raise HTTPException(
            status_code=400,
            detail=f"Malformed or corrupted PDF file: {str(err)}",
        )

    if doc.page_count == 0:
        doc.close()
        raise HTTPException(status_code=400, detail="The uploaded PDF has no pages.")

    pages: List[Dict[str, Any]] = []
    text_pages = 0
    ocr_pages = 0

    try:
        for page_idx in range(doc.page_count):
            page = doc.load_page(page_idx)
            page_num = page_idx + 1
            raw_text = (page.get_text("text") or "").strip()
            alnum_count = len(re.findall(r"[A-Za-z0-9]", raw_text))
            method = "text"

            if alnum_count < 20:
                try:
                    pix = page.get_pixmap(dpi=150)
                    ocr_text = _run_ocr_on_png_bytes(pix.tobytes("png"))
                    if ocr_text:
                        raw_text = ocr_text
                        method = "ocr"
                except Exception:
                    pass

            if method == "ocr" and raw_text:
                ocr_pages += 1
            elif raw_text:
                text_pages += 1

            pages.append(
                {
                    "page": page_num,
                    "raw_text": raw_text,
                    "extraction_method": method,
                }
            )
    finally:
        page_count = doc.page_count
        doc.close()

    if not any(p["raw_text"].strip() for p in pages):
        raise HTTPException(
            status_code=400,
            detail="No readable text could be extracted from this PDF (even after OCR).",
        )

    return {
        "page_count": page_count,
        "text_pages": text_pages,
        "ocr_pages": ocr_pages,
        "pages": pages,
        "max_records": MAX_RECORDS,
    }
