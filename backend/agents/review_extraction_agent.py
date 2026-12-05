import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from backend.bulk_analysis import _safe_cell_value, _segment_page_text, detect_review_columns
from backend.preprocessing import clean_text

REVIEW_TITLE_KEYWORDS = [
    "review_title",
    "title",
    "headline",
    "review_headline",
    "subject",
]

METADATA_LINE_RE = re.compile(
    r"^(?:product\s*(?:name|title)?|item\s*(?:name|title)?|asin|product\s*id|sku|description|about|"
    r"price|mrp|list\s*price|sale\s*price|offer\s*price|discounted\s*price|discount|currency|"
    r"rating|star\s*rating|stars|overall\s*rating|shipping|delivery\s*fee|tax|gst)\s*[:\-]",
    re.IGNORECASE,
)

URL_ONLY_RE = re.compile(r"^https?://\S+$|^www\.\S+$", re.IGNORECASE)


def detect_csv_review_columns(df: pd.DataFrame) -> Dict[str, Any]:
    """Detect review text column and optional review title column."""
    suggested_review, ambiguous_review, column_stats = detect_review_columns(df)

    title_col = None
    for col in df.columns:
        if col == suggested_review:
            continue
        col_l = col.lower().strip()
        if any(kw == col_l or kw in col_l for kw in REVIEW_TITLE_KEYWORDS):
            title_col = col
            break

    return {
        "suggested_review_column": suggested_review,
        "ambiguous_review_column": ambiguous_review,
        "suggested_title_column": title_col,
        "column_stats": column_stats,
    }


def extract_reviews_from_csv(
    df: pd.DataFrame,
    review_column: str,
    filename: str,
    title_column: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Extract customer reviews from CSV rows while preserving row order,
    row numbers, review titles (if present), and missing/invalid status.
    """
    has_title = bool(title_column and title_column in df.columns and title_column != review_column)
    extracted: List[Dict[str, Any]] = []
    seen = set()

    for idx, (_, row) in enumerate(df.iterrows(), start=1):
        raw_val = row[review_column]
        is_missing = raw_val is None or (isinstance(raw_val, float) and np.isnan(raw_val))
        raw_str = "" if is_missing else str(raw_val).strip()

        title_val = _safe_cell_value(row[title_column]) if has_title else ""
        title_str = str(title_val).strip() if title_val not in ("", None) else ""

        if not raw_str or raw_str.lower() in ("nan", "none", "null"):
            status = "Skipped (Empty/Missing)"
            cleaned = ""
            is_dup = False
        elif URL_ONLY_RE.match(raw_str):
            status = "Skipped (URL/Metadata)"
            cleaned = ""
            is_dup = False
        else:
            cleaned = clean_text(raw_str)
            if not cleaned:
                status = "Skipped (No Usable Text)"
                is_dup = False
            else:
                status = "Valid"
                norm = raw_str.lower()
                is_dup = norm in seen
                seen.add(norm)

        extracted.append(
            {
                "row_index": idx,
                "review_title": title_str or None,
                "original_review": raw_str,
                "cleaned_review": cleaned,
                "extraction_status": "Extracted successfully" if status == "Valid" else "Not available",
                "record_status": status,
                "is_duplicate": is_dup,
                "source": {
                    "filename": filename,
                    "row": idx,
                    "column": review_column,
                },
            }
        )

    return extracted


def extract_reviews_from_pdf_sections(
    sections: List[Dict[str, Any]],
    filename: str,
) -> List[Dict[str, Any]]:
    """
    Segment customer reviews from each PDF product section while filtering out
    product metadata lines (prices, ratings, URLs, product headers).
    """
    extracted: List[Dict[str, Any]] = []
    seen = set()

    for sec_idx, sec in enumerate(sections):
        filtered_lines: List[str] = []
        for line in sec.get("lines", []):
            stripped = line.strip()
            if not stripped:
                filtered_lines.append("")
                continue
            if METADATA_LINE_RE.match(stripped) or URL_ONLY_RE.match(stripped):
                continue
            # Strip inline "Customer Review:" prefix if present
            stripped = re.sub(r"^(?:customer\s*)?reviews?\s*[:\-]\s*", "", stripped, flags=re.IGNORECASE).strip()
            if stripped:
                filtered_lines.append(stripped)

        candidate_text = "\n".join(filtered_lines).strip()
        segments = _segment_page_text(candidate_text)
        page_ref = sec["pages"][0] if sec.get("pages") else 1

        for seg in segments:
            cleaned = clean_text(seg)
            if not cleaned:
                continue
            norm = seg.lower()
            is_dup = norm in seen
            seen.add(norm)

            extracted.append(
                {
                    "row_index": len(extracted) + 1,
                    "section_index": sec_idx,
                    "product_name": sec["product_name"],
                    "review_title": None,
                    "original_review": seg,
                    "cleaned_review": cleaned,
                    "extraction_status": "Extracted successfully",
                    "record_status": "Valid",
                    "is_duplicate": is_dup,
                    "extraction_method": sec.get("extraction_method", "text"),
                    "source": {
                        "filename": filename,
                        "page": page_ref,
                        "section": sec.get("source", {}).get("section", f"Page {page_ref}"),
                    },
                }
            )

    return extracted
