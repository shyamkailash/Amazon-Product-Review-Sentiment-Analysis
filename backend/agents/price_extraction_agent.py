import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from backend.bulk_analysis import _safe_cell_value

NOT_AVAILABLE = "Not available in uploaded file"

PRICE_COLUMN_KEYWORDS = [
    "discounted_price",
    "sale_price",
    "offer_price",
    "selling_price",
    "actual_price",
    "original_price",
    "mrp",
    "price",
    "cost",
    "amount",
]

DISCOUNT_COLUMN_KEYWORDS = ["discount_percent", "discount_percentage", "discount"]

CURRENCY_MAP = {
    "₹": "INR",
    "rs.": "INR",
    "rs": "INR",
    "inr": "INR",
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
}

PRICE_TOKEN_RE = re.compile(
    r"(?:(?P<prefix>₹|Rs\.?|INR|\$|USD|€|EUR|£|GBP)\s*(?P<num1>\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?))"
    r"|(?:(?P<num2>\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)\s*(?P<suffix>INR|USD|EUR|GBP))",
    re.IGNORECASE,
)

DISCOUNT_PCT_RE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*%\s*(?:off|discount)", re.IGNORECASE)
SHIPPING_TAX_CONTEXT_RE = re.compile(r"\b(shipping|delivery|freight|tax|gst|vat|fee)\b", re.IGNORECASE)
RATING_CONTEXT_RE = re.compile(r"\b(out\s+of\s+5|stars?|rating)\b|/\s*5\b", re.IGNORECASE)


def _normalize_currency(symbol_or_code: str) -> str:
    return CURRENCY_MAP.get(symbol_or_code.strip().lower(), symbol_or_code.strip().upper())


def parse_price_string(raw: str) -> Optional[Dict[str, Any]]:
    """Parse an explicit monetary price string without inventing currency."""
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or RATING_CONTEXT_RE.search(text):
        return None

    match = PRICE_TOKEN_RE.search(text)
    if match:
        symbol = match.group("prefix") or match.group("suffix") or ""
        num_str = match.group("num1") or match.group("num2")
        try:
            numeric = float(num_str.replace(",", ""))
        except ValueError:
            return None
        return {
            "raw": match.group(0).strip(),
            "numeric": numeric,
            "currency": _normalize_currency(symbol) if symbol else NOT_AVAILABLE,
        }
    return None


def detect_csv_price_columns(df: pd.DataFrame) -> Dict[str, Optional[str]]:
    """Detect price, original price, discounted price, and discount % columns in CSV."""
    price_col = None
    orig_col = None
    disc_price_col = None
    disc_pct_col = None
    currency_col = None

    for col in df.columns:
        cl = col.lower().strip()
        if cl in ("currency", "curr", "currency_code"):
            currency_col = col
        elif any(k in cl for k in ("original_price", "mrp", "list_price", "actual_price")):
            orig_col = orig_col or col
        elif any(k in cl for k in ("discounted_price", "sale_price", "offer_price", "selling_price")):
            disc_price_col = disc_price_col or col
        elif any(k in cl for k in DISCOUNT_COLUMN_KEYWORDS):
            disc_pct_col = disc_pct_col or col
        elif any(k == cl or k in cl for k in ("price", "cost", "amount")):
            price_col = price_col or col

    return {
        "price_column": disc_price_col or price_col,
        "original_price_column": orig_col,
        "discounted_price_column": disc_price_col,
        "discount_percent_column": disc_pct_col,
        "currency_column": currency_col,
    }


def extract_price_from_csv_row(row: pd.Series, col_map: Dict[str, Optional[str]]) -> Dict[str, Any]:
    """Extract price, currency, original price, and discount info from a CSV row."""
    price_col = col_map.get("price_column")
    orig_col = col_map.get("original_price_column")
    disc_col = col_map.get("discounted_price_column")
    pct_col = col_map.get("discount_percent_column")
    curr_col = col_map.get("currency_column")

    explicit_curr = NOT_AVAILABLE
    if curr_col and curr_col in row.index:
        cv = str(_safe_cell_value(row[curr_col])).strip()
        if cv and cv.lower() not in ("nan", "none", "null"):
            explicit_curr = _normalize_currency(cv)

    def _read_price_col(col_name: Optional[str]) -> Tuple[str, str]:
        if not col_name or col_name not in row.index:
            return NOT_AVAILABLE, NOT_AVAILABLE
        val = _safe_cell_value(row[col_name])
        if val == "" or val is None:
            return NOT_AVAILABLE, NOT_AVAILABLE
        s_val = str(val).strip()
        if s_val.lower() in ("nan", "none", "null"):
            return NOT_AVAILABLE, NOT_AVAILABLE

        parsed = parse_price_string(s_val)
        if parsed:
            curr = parsed["currency"] if parsed["currency"] != NOT_AVAILABLE else explicit_curr
            return parsed["raw"], curr

        # Bare number in an explicit price column
        clean_num = s_val.replace(",", "")
        try:
            float(clean_num)
            return s_val, explicit_curr
        except ValueError:
            return NOT_AVAILABLE, NOT_AVAILABLE

    selling_price, selling_curr = _read_price_col(price_col)
    orig_price, orig_curr = _read_price_col(orig_col)
    disc_price, disc_curr = _read_price_col(disc_col)

    discount_pct = NOT_AVAILABLE
    if pct_col and pct_col in row.index:
        pv = str(_safe_cell_value(row[pct_col])).strip()
        if pv and pv.lower() not in ("nan", "none", "null"):
            discount_pct = pv if "%" in pv else f"{pv}%"

    final_currency = (
        selling_curr
        if selling_curr != NOT_AVAILABLE
        else (orig_curr if orig_curr != NOT_AVAILABLE else disc_curr)
    )

    has_any = selling_price != NOT_AVAILABLE or orig_price != NOT_AVAILABLE
    return {
        "price": selling_price if selling_price != NOT_AVAILABLE else orig_price,
        "currency": final_currency,
        "original_price": orig_price,
        "discounted_price": disc_price,
        "discount_percentage": discount_pct,
        "candidates": [selling_price] if selling_price != NOT_AVAILABLE else [],
        "extraction_status": "Extracted successfully" if has_any else "Not available",
    }


def extract_price_from_pdf_text(text: str) -> Dict[str, Any]:
    """
    Extract prices from a PDF product section while ignoring ratings, shipping fees, and taxes.
    Marks multiple conflicting prices as Ambiguous / Requires manual verification.
    """
    if not text or not text.strip():
        return {
            "price": NOT_AVAILABLE,
            "currency": NOT_AVAILABLE,
            "original_price": NOT_AVAILABLE,
            "discounted_price": NOT_AVAILABLE,
            "discount_percentage": NOT_AVAILABLE,
            "candidates": [],
            "extraction_status": "Not available",
        }

    orig_price = NOT_AVAILABLE
    disc_price = NOT_AVAILABLE
    selling_candidates: List[Dict[str, Any]] = []
    discount_pct = NOT_AVAILABLE

    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if SHIPPING_TAX_CONTEXT_RE.search(stripped) and not re.search(r"\b(price|mrp|offer|deal)\b", stripped, re.I):
            continue
        if RATING_CONTEXT_RE.search(stripped) and not PRICE_TOKEN_RE.search(stripped):
            continue

        m_pct = DISCOUNT_PCT_RE.search(stripped)
        if m_pct and discount_pct == NOT_AVAILABLE:
            discount_pct = f"{m_pct.group(1)}%"

        for match in PRICE_TOKEN_RE.finditer(stripped):
            symbol = match.group("prefix") or match.group("suffix") or ""
            num_str = match.group("num1") or match.group("num2")
            try:
                numeric = float(num_str.replace(",", ""))
            except ValueError:
                continue
            item = {
                "raw": match.group(0).strip(),
                "numeric": numeric,
                "currency": _normalize_currency(symbol) if symbol else NOT_AVAILABLE,
                "context": stripped[:120],
            }

            if re.search(r"\b(mrp|original\s*price|list\s*price|was)\b", stripped, re.I):
                if orig_price == NOT_AVAILABLE:
                    orig_price = item["raw"]
                selling_candidates.append(item)
            elif re.search(r"\b(discounted\s*price|sale\s*price|offer\s*price|deal\s*price|now)\b", stripped, re.I):
                if disc_price == NOT_AVAILABLE:
                    disc_price = item["raw"]
                selling_candidates.append(item)
            else:
                selling_candidates.append(item)

    if not selling_candidates:
        return {
            "price": NOT_AVAILABLE,
            "currency": NOT_AVAILABLE,
            "original_price": orig_price,
            "discounted_price": disc_price,
            "discount_percentage": discount_pct,
            "candidates": [],
            "extraction_status": "Not available",
        }

    unique_raws = list(dict.fromkeys(c["raw"] for c in selling_candidates))
    currencies = list(dict.fromkeys(c["currency"] for c in selling_candidates if c["currency"] != NOT_AVAILABLE))
    currency = currencies[0] if len(currencies) == 1 else (currencies[0] if currencies else NOT_AVAILABLE)

    # Clear single price OR clear original + discounted pair
    if len(unique_raws) == 1:
        status = "Extracted successfully"
        primary_price = unique_raws[0]
    elif disc_price != NOT_AVAILABLE:
        status = "Extracted successfully"
        primary_price = disc_price
    else:
        status = "Requires manual verification"
        primary_price = " / ".join(unique_raws)

    return {
        "price": primary_price,
        "currency": currency,
        "original_price": orig_price,
        "discounted_price": disc_price,
        "discount_percentage": discount_pct,
        "candidates": unique_raws,
        "extraction_status": status,
    }
