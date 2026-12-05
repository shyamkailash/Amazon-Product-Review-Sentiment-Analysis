import re
from typing import Any, Dict, List, Optional

import pandas as pd

from backend.bulk_analysis import _safe_cell_value

NOT_AVAILABLE = "Not available in uploaded file"

RATING_COLUMN_KEYWORDS = [
    "star_rating",
    "rating",
    "ratings",
    "stars",
    "score",
    "overall_rating",
]

RATING_TEXT_RE = re.compile(
    r"(?:rating\s*[:\-]?\s*)?(\d(?:\.\d{1,2})?)\s*(?:/\s*5|out\s+of\s+5|stars?)",
    re.IGNORECASE,
)


def detect_csv_rating_column(df: pd.DataFrame) -> Optional[str]:
    """Detect a rating column in CSV if present."""
    for col in df.columns:
        cl = col.lower().strip()
        if any(kw == cl or kw in cl for kw in RATING_COLUMN_KEYWORDS):
            return col
    return None


def parse_rating_value(raw: Any) -> Dict[str, Any]:
    """Parse and validate a 0-5 star rating without fabricating values."""
    if raw is None or raw == "":
        return {"raw": NOT_AVAILABLE, "numeric": None, "extraction_status": "Not available"}

    s = str(raw).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return {"raw": NOT_AVAILABLE, "numeric": None, "extraction_status": "Not available"}

    m = RATING_TEXT_RE.search(s)
    if m:
        val = float(m.group(1))
        if 0.0 <= val <= 5.0:
            return {"raw": s, "numeric": round(val, 2), "extraction_status": "Extracted successfully"}
        return {"raw": NOT_AVAILABLE, "numeric": None, "extraction_status": "Not available"}

    # Bare numeric rating (e.g., 4 or 4.5)
    try:
        val = float(s)
        if 0.0 <= val <= 5.0:
            return {"raw": s, "numeric": round(val, 2), "extraction_status": "Extracted successfully"}
    except ValueError:
        pass

    return {"raw": NOT_AVAILABLE, "numeric": None, "extraction_status": "Not available"}


def extract_rating_from_pdf_text(text: str) -> Dict[str, Any]:
    """Extract explicit customer/product star ratings from PDF section text."""
    if not text or not text.strip():
        return {"raw": NOT_AVAILABLE, "numeric": None, "extraction_status": "Not available"}

    matches: List[float] = []
    raw_matches: List[str] = []
    for m in RATING_TEXT_RE.finditer(text):
        val = float(m.group(1))
        if 0.0 <= val <= 5.0:
            matches.append(val)
            raw_matches.append(m.group(0).strip())

    if not matches:
        return {"raw": NOT_AVAILABLE, "numeric": None, "extraction_status": "Not available"}

    avg_val = round(sum(matches) / len(matches), 2)
    return {
        "raw": raw_matches[0] if len(raw_matches) == 1 else f"{avg_val}/5 ({len(raw_matches)} ratings)",
        "numeric": avg_val,
        "extraction_status": "Extracted successfully",
    }
