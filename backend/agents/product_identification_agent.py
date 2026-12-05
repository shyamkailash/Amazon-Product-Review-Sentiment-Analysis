import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from backend.bulk_analysis import _safe_cell_value

UNKNOWN_PRODUCT_LABEL = "Unknown Product (Not available in uploaded file)"
NOT_AVAILABLE = "Not available in uploaded file"

PRODUCT_NAME_KEYWORDS = [
    "product_name",
    "product_title",
    "item_name",
    "product",
    "item",
    "model_name",
    "brand_product",
    "name",
]

PRODUCT_ID_KEYWORDS = [
    "asin",
    "asins",
    "product_id",
    "item_id",
    "sku",
    "product_code",
]

DESCRIPTION_KEYWORDS = [
    "product_description",
    "description",
    "about_product",
    "about",
    "details",
    "specs",
    "specification",
]


def _score_column(col: str, series: pd.Series, keywords: List[str], prefer_short: bool = False) -> float:
    non_null = series.dropna().astype(str).str.strip()
    non_empty = non_null[non_null != ""]
    if len(non_empty) == 0:
        return 0.0

    col_lower = col.lower().strip()
    name_score = 0.0
    for idx, kw in enumerate(keywords):
        if col_lower == kw:
            name_score = 100.0 - idx * 3
            break
        if kw in col_lower:
            name_score = max(name_score, 70.0 - idx * 3)

    avg_len = float(non_empty.str.len().mean())
    if prefer_short and avg_len > 160:
        name_score *= 0.6

    return round(name_score, 2)


def detect_csv_product_columns(df: pd.DataFrame) -> Dict[str, Any]:
    """
    Inspect CSV columns and sample values to detect product name, product ID/ASIN,
    and product description columns. Flags ambiguity when uncertain.
    """
    name_candidates: List[Tuple[float, str]] = []
    id_candidates: List[Tuple[float, str]] = []
    desc_candidates: List[Tuple[float, str]] = []

    for col in df.columns:
        cl = col.lower().strip()
        if not cl.startswith("reviews.") and "url" not in cl:
            s_name = _score_column(col, df[col], PRODUCT_NAME_KEYWORDS, prefer_short=True)
            if s_name > 0:
                name_candidates.append((s_name, col))
        s_id = _score_column(col, df[col], PRODUCT_ID_KEYWORDS, prefer_short=True)
        s_desc = _score_column(col, df[col], DESCRIPTION_KEYWORDS, prefer_short=False)
        if s_id > 0:
            id_candidates.append((s_id, col))
        if s_desc > 0:
            desc_candidates.append((s_desc, col))

    name_candidates.sort(key=lambda x: x[0], reverse=True)
    id_candidates.sort(key=lambda x: x[0], reverse=True)
    desc_candidates.sort(key=lambda x: x[0], reverse=True)

    suggested_name = name_candidates[0][1] if name_candidates and name_candidates[0][0] >= 50.0 else None
    ambiguous_name = bool(
        suggested_name is None
        or (len(name_candidates) > 1 and (name_candidates[0][0] - name_candidates[1][0]) < 15.0)
    )

    suggested_id = id_candidates[0][1] if id_candidates and id_candidates[0][0] >= 60.0 else None
    suggested_desc = desc_candidates[0][1] if desc_candidates and desc_candidates[0][0] >= 60.0 else None

    return {
        "suggested_product_column": suggested_name,
        "ambiguous_product_column": ambiguous_name,
        "suggested_product_id_column": suggested_id,
        "suggested_description_column": suggested_desc,
    }


def identify_products_from_csv(
    df: pd.DataFrame,
    filename: str,
    product_column: Optional[str] = None,
    product_id_column: Optional[str] = None,
    description_column: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Identify product metadata per CSV row while preserving original names and source info.
    """
    row_products: List[Dict[str, Any]] = []
    has_prod_col = bool(product_column and product_column in df.columns)
    has_id_col = bool(product_id_column and product_id_column in df.columns)
    has_desc_col = bool(description_column and description_column in df.columns)

    for idx, (_, row) in enumerate(df.iterrows(), start=1):
        raw_name = _safe_cell_value(row[product_column]) if has_prod_col else ""
        name_str = str(raw_name).strip() if raw_name != "" else ""

        if name_str and name_str.lower() not in ("nan", "none", "null"):
            product_name = name_str
            status = "Extracted successfully"
        else:
            product_name = UNKNOWN_PRODUCT_LABEL
            status = "Not available"

        raw_id = _safe_cell_value(row[product_id_column]) if has_id_col else ""
        prod_id = str(raw_id).strip() if raw_id not in ("", None) else NOT_AVAILABLE
        if prod_id.lower() in ("nan", "none", "null", ""):
            prod_id = NOT_AVAILABLE

        raw_desc = _safe_cell_value(row[description_column]) if has_desc_col else ""
        desc = str(raw_desc).strip() if raw_desc not in ("", None) else NOT_AVAILABLE
        if desc.lower() in ("nan", "none", "null", ""):
            desc = NOT_AVAILABLE

        row_products.append(
            {
                "row_index": idx,
                "product_name": product_name,
                "product_id": prod_id,
                "description": desc,
                "extraction_status": status,
                "source": {
                    "filename": filename,
                    "row": idx,
                    "column": product_column if has_prod_col else None,
                },
            }
        )

    return row_products


def identify_products_from_pdf_pages(
    pages: List[Dict[str, Any]],
    filename: str,
) -> List[Dict[str, Any]]:
    """
    Segment PDF document pages into product sections.
    Detects explicit product headings (e.g., 'Product Name:', 'Product:', 'Item:')
    and preserves page references without merging unrelated products.
    """
    sections: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    heading_re = re.compile(
        r"^(?:product\s*(?:name|title)?|item\s*(?:name|title)?|model)\s*[:\-]\s*(.+)$",
        re.IGNORECASE,
    )
    asin_re = re.compile(r"^(?:asin|product\s*id|sku|item\s*id)\s*[:\-]\s*([A-Za-z0-9\-_]+)$", re.IGNORECASE)
    desc_re = re.compile(r"^(?:product\s*description|description|about(?:\s+this\s+item)?)\s*[:\-]\s*(.+)$", re.IGNORECASE)
    divider_re = re.compile(r"^[-_=*]{3,}$")

    for page_info in pages:
        page_num = page_info["page"]
        method = page_info["extraction_method"]
        raw_text = page_info.get("raw_text", "")
        if not raw_text.strip():
            continue

        for raw_line in raw_text.replace("\r\n", "\n").split("\n"):
            line = raw_line.strip()
            if not line:
                if current is not None:
                    current["lines"].append("")
                continue

            if divider_re.match(line):
                if current is not None and current["lines"]:
                    sections.append(current)
                    current = None
                continue

            m_head = heading_re.match(line)
            if m_head:
                if current is not None:
                    sections.append(current)
                prod_name = m_head.group(1).strip()
                current = {
                    "product_name": prod_name or UNKNOWN_PRODUCT_LABEL,
                    "product_id": NOT_AVAILABLE,
                    "description": NOT_AVAILABLE,
                    "extraction_status": "Extracted successfully" if prod_name else "Not available",
                    "pages": [page_num],
                    "extraction_method": method,
                    "lines": [],
                    "metadata_lines": [line],
                    "source": {
                        "filename": filename,
                        "page": page_num,
                        "section": prod_name or "Unnamed Section",
                    },
                }
                continue

            if current is None:
                current = {
                    "product_name": UNKNOWN_PRODUCT_LABEL,
                    "product_id": NOT_AVAILABLE,
                    "description": NOT_AVAILABLE,
                    "extraction_status": "Not available",
                    "pages": [page_num],
                    "extraction_method": method,
                    "lines": [],
                    "metadata_lines": [],
                    "source": {
                        "filename": filename,
                        "page": page_num,
                        "section": f"Page {page_num}",
                    },
                }
            elif page_num not in current["pages"]:
                current["pages"].append(page_num)

            m_asin = asin_re.match(line)
            if m_asin:
                current["product_id"] = m_asin.group(1).strip()
                current["metadata_lines"].append(line)
                continue

            m_desc = desc_re.match(line)
            if m_desc:
                current["description"] = m_desc.group(1).strip()
                current["metadata_lines"].append(line)
                continue

            current["lines"].append(line)

    if current is not None:
        sections.append(current)

    for sec in sections:
        sec["section_text"] = "\n".join(sec["lines"]).strip()

    return sections
