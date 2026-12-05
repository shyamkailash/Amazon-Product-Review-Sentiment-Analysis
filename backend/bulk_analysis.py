import io
import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

import pymupdf
import numpy as np
import pandas as pd
from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from backend.preprocessing import clean_text

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".pdf"}
MAX_FILE_SIZE_BYTES = int(os.getenv("BULK_MAX_FILE_SIZE_MB", "15")) * 1024 * 1024
MAX_RECORDS = int(os.getenv("BULK_MAX_RECORDS", "5000"))
BATCH_SIZE = int(os.getenv("BULK_BATCH_SIZE", "500"))
CACHE_MAX_ITEMS = 25
CACHE_TTL_SECONDS = 3600  # 1 hour

REVIEW_COLUMN_KEYWORDS = [
    "review_text",
    "review",
    "reviews",
    "text",
    "comment",
    "comments",
    "feedback",
    "content",
    "body",
    "opinion",
    "message",
    "summary",
    "description",
]

# Lazy-loaded OCR engine so startup stays fast if no scanned PDF is uploaded
_ocr_engine = None
_ocr_lock = threading.Lock()


def get_ocr_engine():
    """Lazily initialize RapidOCR engine once per process."""
    global _ocr_engine
    if _ocr_engine is None:
        with _ocr_lock:
            if _ocr_engine is None:
                from rapidocr_onnxruntime import RapidOCR

                _ocr_engine = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)
    return _ocr_engine


# ---------------------------------------------------------------------------
# Bounded TTL In-Memory Store
# ---------------------------------------------------------------------------


class BoundedTTLStore:
    """Thread-safe bounded OrderedDict with TTL expiration."""

    def __init__(self, max_items: int = CACHE_MAX_ITEMS, ttl_seconds: int = CACHE_TTL_SECONDS):
        self._store: OrderedDict[str, Tuple[float, Dict[str, Any]]] = OrderedDict()
        self._max_items = max_items
        self._ttl = ttl_seconds
        self._lock = threading.Lock()

    def _evict_expired(self) -> None:
        now = time.time()
        expired_keys = [k for k, (ts, _) in self._store.items() if now - ts > self._ttl]
        for k in expired_keys:
            self._store.pop(k, None)

    def set(self, key: str, value: Dict[str, Any]) -> None:
        with self._lock:
            self._evict_expired()
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (time.time(), value)
            while len(self._store) > self._max_items:
                self._store.popitem(last=False)

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._evict_expired()
            item = self._store.get(key)
            if item is None:
                return None
            ts, value = item
            if time.time() - ts > self._ttl:
                self._store.pop(key, None)
                return None
            self._store.move_to_end(key)
            return value


upload_store = BoundedTTLStore()
analysis_store = BoundedTTLStore()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def sanitize_filename(filename: Optional[str]) -> str:
    """Strip any directory components and return a safe display filename."""
    if not filename:
        return "uploaded_file"
    base = os.path.basename(filename.replace("\\", "/"))
    cleaned = re.sub(r"[^A-Za-z0-9._\- ]+", "_", base).strip()
    return cleaned or "uploaded_file"


def validate_file(filename: Optional[str], content: bytes) -> Tuple[str, str]:
    """Validate extension and size; return (safe_filename, extension)."""
    safe_name = sanitize_filename(filename)
    _, ext = os.path.splitext(safe_name)
    ext = ext.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext or 'unknown'}'. Allowed formats: .csv, .xlsx, .pdf",
        )

    if not content or len(content) == 0:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    if len(content) > MAX_FILE_SIZE_BYTES:
        max_mb = MAX_FILE_SIZE_BYTES // (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"File size exceeds the {max_mb} MB limit.",
        )

    return safe_name, ext


def _safe_cell_value(val: Any) -> Any:
    """Convert Pandas/NumPy scalar values into JSON-safe primitives."""
    if val is None:
        return ""
    try:
        if pd.isna(val):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(val, (np.bool_,)):
        return bool(val)
    if isinstance(val, (np.integer,)):
        return int(val)
    if isinstance(val, (np.floating,)):
        if np.isnan(val) or np.isinf(val):
            return ""
        return float(val)
    return str(val) if not isinstance(val, (str, int, float, bool)) else val


# ---------------------------------------------------------------------------
# Tabular (CSV / Excel) Parsing & Column Detection
# ---------------------------------------------------------------------------


def parse_tabular_file(content: bytes, ext: str) -> pd.DataFrame:
    """Parse CSV or Excel bytes into a Pandas DataFrame safely."""
    if ext == ".csv":
        df = None
        last_err = None
        for encoding in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                df = pd.read_csv(io.BytesIO(content), encoding=encoding)
                break
            except UnicodeDecodeError as err:
                last_err = err
            except pd.errors.EmptyDataError:
                raise HTTPException(status_code=400, detail="The CSV file contains no data.")
            except Exception as err:
                raise HTTPException(
                    status_code=400,
                    detail=f"Malformed CSV file: {str(err)}",
                )
        if df is None:
            raise HTTPException(
                status_code=400,
                detail=f"Unable to decode CSV file: {str(last_err)}",
            )
    elif ext == ".xlsx":
        try:
            df = pd.read_excel(io.BytesIO(content), engine="openpyxl")
        except Exception as err:
            raise HTTPException(
                status_code=400,
                detail=f"Malformed or corrupted Excel file: {str(err)}",
            )
    else:
        raise HTTPException(status_code=400, detail="Unsupported tabular format.")

    if df.empty or len(df.columns) == 0:
        raise HTTPException(
            status_code=400,
            detail="The uploaded dataset contains no rows or columns.",
        )

    if len(df) > MAX_RECORDS:
        raise HTTPException(
            status_code=400,
            detail=f"Dataset contains {len(df)} records, exceeding the maximum limit of {MAX_RECORDS} records.",
        )

    # Ensure string column names while preserving order
    df.columns = [str(col) for col in df.columns]
    return df


def detect_review_columns(df: pd.DataFrame) -> Tuple[Optional[str], bool, List[Dict[str, Any]]]:
    """
    Score columns to detect the most likely review-text column.
    Returns (suggested_column, ambiguous, column_stats).
    """
    scores: List[Tuple[float, str]] = []
    column_stats: List[Dict[str, Any]] = []

    for col in df.columns:
        series = df[col]
        non_null = series.dropna().astype(str).str.strip()
        non_empty = non_null[non_null != ""]
        non_empty_ratio = len(non_empty) / max(len(df), 1)

        sample = non_empty.head(200)
        avg_len = float(sample.str.len().mean()) if len(sample) > 0 else 0.0
        # Check if values look mostly numeric or URLs
        numeric_ratio = 0.0
        url_ratio = 0.0
        if len(sample) > 0:
            numeric_like = sample.str.fullmatch(r"[\d.,+\-\s]+").sum()
            numeric_ratio = numeric_like / len(sample)
            url_like = sample.str.contains(r"^\s*(?:https?://|www\.)", case=False, regex=True).sum()
            url_ratio = url_like / len(sample)

        col_lower = col.lower().strip()
        leaf = col_lower.split(".")[-1]
        is_excluded_col = any(
            bad in col_lower
            for bad in ("url", "link", "href", "image", "asin", "sku", "date", "time", "user", "city", "province", "sourceurl", "do_recommend")
        ) or url_ratio > 0.3

        if is_excluded_col:
            total_score = 0.0
        else:
            name_score = 0.0
            if col_lower in ("reviews.text", "review.text", "review_text", "reviewtext"):
                name_score = 110.0
            elif leaf in ("text", "review", "reviews", "comment", "comments", "feedback", "body", "content"):
                name_score = 92.0
            else:
                for idx, kw in enumerate(REVIEW_COLUMN_KEYWORDS):
                    if col_lower == kw:
                        name_score = 100.0 - idx * 2
                        break
                    if kw in col_lower:
                        name_score = max(name_score, 70.0 - idx * 2)

            text_score = min(avg_len, 120.0) * 0.5 * non_empty_ratio * (1.0 - numeric_ratio) * (1.0 - url_ratio)
            total_score = name_score + text_score

        scores.append((total_score, col))
        column_stats.append(
            {
                "name": col,
                "non_empty_count": int(len(non_empty)),
                "missing_count": int(len(df) - len(non_empty)),
                "avg_length": round(avg_len, 1),
                "score": round(total_score, 2),
            }
        )

    scores.sort(key=lambda x: x[0], reverse=True)
    if not scores:
        return None, True, column_stats

    top_score, top_col = scores[0]
    second_score = scores[1][0] if len(scores) > 1 else 0.0

    # Ambiguous if top score is low or closely tied with second best
    ambiguous = bool(
        top_score < 20.0
        or (len(scores) > 1 and (top_score - second_score) < 12.0 and second_score > 15.0)
    )
    suggested = top_col if top_score >= 10.0 else None

    return suggested, ambiguous, column_stats


def compute_column_record_counts(df: pd.DataFrame, review_col: Optional[str]) -> Dict[str, int]:
    """Compute valid, missing/empty, invalid (no usable text), and duplicate counts for a column."""
    total = len(df)
    if not review_col or review_col not in df.columns:
        return {
            "total_records": total,
            "valid_reviews": 0,
            "missing_or_empty": 0,
            "invalid_no_text": 0,
            "duplicate_reviews": 0,
        }

    missing_or_empty = 0
    invalid_no_text = 0
    valid_reviews = 0
    seen = set()
    duplicate_reviews = 0

    for val in df[review_col]:
        if val is None or (isinstance(val, float) and np.isnan(val)):
            missing_or_empty += 1
            continue
        text = str(val).strip()
        if not text or text.lower() in ("nan", "none", "null"):
            missing_or_empty += 1
            continue
        cleaned = clean_text(text)
        if not cleaned:
            invalid_no_text += 1
            continue
        valid_reviews += 1
        norm = text.lower()
        if norm in seen:
            duplicate_reviews += 1
        else:
            seen.add(norm)

    return {
        "total_records": total,
        "valid_reviews": valid_reviews,
        "missing_or_empty": missing_or_empty,
        "invalid_no_text": invalid_no_text,
        "duplicate_reviews": duplicate_reviews,
    }


# ---------------------------------------------------------------------------
# PDF Extraction & Segmentation (PyMuPDF + RapidOCR)
# ---------------------------------------------------------------------------


def _segment_page_text(raw_text: str) -> List[str]:
    """
    Segment extracted page text into individual candidate reviews without
    silently merging the entire document into one review.
    """
    if not raw_text or not raw_text.strip():
        return []

    # Normalize line endings
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")

    # Remove standalone page number lines like "Page 1 of 3" or "- 1 -"
    lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if re.fullmatch(r"(page\s*\d+(\s*of\s*\d+)?|[-–—]\s*\d+\s*[-–—])", stripped, flags=re.IGNORECASE):
            continue
        lines.append(line)
    text = "\n".join(lines).strip()

    if not text:
        return []

    # 1. Split on explicit horizontal dividers
    divider_blocks = re.split(r"\n\s*[-_=*]{3,}\s*\n", text)
    segments: List[str] = []

    for block in divider_blocks:
        block = block.strip()
        if not block:
            continue

        # 2. Split on numbered/labelled review markers (e.g. "Review 1:", "1.", "1)", "• ")
        marker_pattern = r"(?m)(?=^(?:review\s*#?\d+\s*[:\-]|customer\s*review\s*#?\d*\s*[:\-]|\d{1,4}[\.\)]\s+|[•●▪\-]\s+))"
        marker_parts = [p.strip() for p in re.split(marker_pattern, block, flags=re.IGNORECASE) if p.strip()]

        if len(marker_parts) > 1:
            for part in marker_parts:
                cleaned_part = re.sub(
                    r"^(?:review\s*#?\d+\s*[:\-]|customer\s*review\s*#?\d*\s*[:\-]|\d{1,4}[\.\)]\s+|[•●▪\-]\s+)",
                    "",
                    part,
                    flags=re.IGNORECASE,
                ).strip()
                if cleaned_part:
                    segments.append(cleaned_part)
            continue

        # 3. Split on blank lines (paragraph separation)
        para_parts = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n+", block) if p.strip()]
        if len(para_parts) > 1:
            segments.extend(para_parts)
            continue

        # 4. If single block has multiple distinct lines that look like separate entries, split by line
        line_parts = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if len(line_parts) > 1 and all(len(ln) >= 12 for ln in line_parts):
            segments.extend(line_parts)
        else:
            segments.append(re.sub(r"\s+", " ", block).strip())

    return [seg for seg in segments if seg]


def _windows_winrt_ocr(img_bytes: bytes) -> str:
    """Fallback OCR on Windows using built-in Windows.Media.Ocr (low memory footprint)."""
    import subprocess
    import tempfile

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(img_bytes)
            tmp_path = tmp.name

        ps_script = (
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
            "$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]; "
            "$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]; "
            "$null = [Windows.Media.Ocr.OcrEngine,Windows.Media.Ocr,ContentType=WindowsRuntime]; "
            "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]; "
            "function Await($op, $type) { $m = $asTaskGeneric.MakeGenericMethod($type); $t = $m.Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }; "
            f"$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{tmp_path}')) ([Windows.Storage.StorageFile]); "
            "$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]); "
            "$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]); "
            "$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]); "
            "$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); "
            "$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult]); "
            "$res.Lines | ForEach-Object { $_.Text }"
        )
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if completed.returncode == 0 and completed.stdout:
            return completed.stdout.strip()
    except Exception:
        pass
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return ""


def _run_ocr_on_png_bytes(img_bytes: bytes) -> str:
    """Run OCR on PNG image bytes using Windows WinRT OCR (on Windows) or RapidOCR."""
    if os.name == "nt":
        win_text = _windows_winrt_ocr(img_bytes)
        if win_text:
            return win_text

    try:
        ocr = get_ocr_engine()
        ocr_result, _ = ocr(img_bytes)
        if ocr_result:
            lines = [item[1] for item in ocr_result if len(item) >= 2 and item[1]]
            text = "\n".join(lines).strip()
            if text:
                return text
    except Exception:
        pass

    return ""


def extract_pdf_reviews(content: bytes) -> Dict[str, Any]:
    """
    Extract reviews from a text-based or scanned PDF using PyMuPDF and RapidOCR.
    Preserves page numbers and extraction method per segmented review.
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

    extracted_reviews: List[Dict[str, Any]] = []
    ocr_pages = 0
    text_pages = 0

    try:
        for page_idx in range(doc.page_count):
            page = doc.load_page(page_idx)
            page_num = page_idx + 1
            raw_text = (page.get_text("text") or "").strip()
            alnum_count = len(re.findall(r"[A-Za-z0-9]", raw_text))

            method = "text"
            if alnum_count < 20:
                # Likely scanned/image-based page -> run OCR
                try:
                    pix = page.get_pixmap(dpi=150)
                    img_bytes = pix.tobytes("png")
                    ocr_text = _run_ocr_on_png_bytes(img_bytes)
                    if ocr_text:
                        raw_text = ocr_text
                        method = "ocr"
                except Exception:
                    # Keep whatever text was found if OCR fails on a page
                    pass

            if method == "ocr" and raw_text:
                ocr_pages += 1
            elif raw_text:
                text_pages += 1

            segments = _segment_page_text(raw_text)
            for seg in segments:
                extracted_reviews.append(
                    {
                        "id": len(extracted_reviews) + 1,
                        "page": page_num,
                        "extraction_method": method,
                        "text": seg,
                    }
                )
    finally:
        page_count = doc.page_count
        doc.close()

    if not extracted_reviews:
        raise HTTPException(
            status_code=400,
            detail="No readable review text could be extracted from this PDF (even after OCR).",
        )

    if len(extracted_reviews) > MAX_RECORDS:
        extracted_reviews = extracted_reviews[:MAX_RECORDS]

    return {
        "page_count": page_count,
        "text_pages": text_pages,
        "ocr_pages": ocr_pages,
        "extracted_reviews": extracted_reviews,
    }


# ---------------------------------------------------------------------------
# Batch ML Prediction & Statistics
# ---------------------------------------------------------------------------


def run_batch_analysis(
    records: List[Dict[str, Any]],
    model: Any,
    tfidf: Any,
    original_columns: List[str],
    review_column: Optional[str],
    filename: str,
    file_type: str,
) -> Dict[str, Any]:
    """
    Run batch TF-IDF + Logistic Regression sentiment prediction on records.
    Each record in `records` has:
      - row_index: int (1-based)
      - original_data: dict (original columns/values)
      - raw_text: Optional[str]
    """
    seen_texts = set()
    valid_indices: List[int] = []
    cleaned_texts: List[str] = []

    processed_rows: List[Dict[str, Any]] = []

    for idx, rec in enumerate(records):
        raw_val = rec.get("raw_text")
        is_missing = raw_val is None or (isinstance(raw_val, float) and np.isnan(raw_val))
        raw_str = "" if is_missing else str(raw_val).strip()

        if not raw_str or raw_str.lower() in ("nan", "none", "null"):
            processed_rows.append(
                {
                    "row_index": rec["row_index"],
                    "original_data": rec["original_data"],
                    "original_review": "",
                    "cleaned_review": "",
                    "predicted_sentiment": None,
                    "sentiment_label": None,
                    "confidence": None,
                    "status": "Skipped (Empty/Missing)",
                    "is_duplicate": False,
                }
            )
            continue

        cleaned = clean_text(raw_str)
        if not cleaned:
            processed_rows.append(
                {
                    "row_index": rec["row_index"],
                    "original_data": rec["original_data"],
                    "original_review": raw_str,
                    "cleaned_review": "",
                    "predicted_sentiment": None,
                    "sentiment_label": None,
                    "confidence": None,
                    "status": "Skipped (No Usable Text)",
                    "is_duplicate": False,
                }
            )
            continue

        norm = raw_str.lower()
        is_dup = norm in seen_texts
        seen_texts.add(norm)

        processed_rows.append(
            {
                "row_index": rec["row_index"],
                "original_data": rec["original_data"],
                "original_review": raw_str,
                "cleaned_review": cleaned,
                "predicted_sentiment": None,
                "sentiment_label": None,
                "confidence": None,
                "status": "Pending",
                "is_duplicate": is_dup,
            }
        )
        valid_indices.append(idx)
        cleaned_texts.append(cleaned)

    # Batch prediction
    for start in range(0, len(valid_indices), BATCH_SIZE):
        batch_idx = valid_indices[start : start + BATCH_SIZE]
        batch_txt = cleaned_texts[start : start + BATCH_SIZE]

        try:
            vectors = tfidf.transform(batch_txt)
            preds = model.predict(vectors)
            probs = model.predict_proba(vectors)

            for offset, row_pos in enumerate(batch_idx):
                label = int(preds[offset])
                conf = round(float(np.max(probs[offset]) * 100), 2)
                sentiment = "Positive" if label == 1 else "Negative"
                processed_rows[row_pos]["predicted_sentiment"] = sentiment
                processed_rows[row_pos]["sentiment_label"] = label
                processed_rows[row_pos]["confidence"] = conf
                processed_rows[row_pos]["status"] = "Analyzed"
        except Exception:
            # Fallback to per-record prediction so one failure never crashes the batch
            for offset, row_pos in enumerate(batch_idx):
                try:
                    vec = tfidf.transform([batch_txt[offset]])
                    label = int(model.predict(vec)[0])
                    prob = model.predict_proba(vec)[0]
                    conf = round(float(np.max(prob) * 100), 2)
                    sentiment = "Positive" if label == 1 else "Negative"
                    processed_rows[row_pos]["predicted_sentiment"] = sentiment
                    processed_rows[row_pos]["sentiment_label"] = label
                    processed_rows[row_pos]["confidence"] = conf
                    processed_rows[row_pos]["status"] = "Analyzed"
                except Exception as rec_err:
                    processed_rows[row_pos]["status"] = f"Failed ({str(rec_err)[:60]})"

    # Compute summary statistics from actual predictions
    total_records = len(processed_rows)
    analyzed_rows = [r for r in processed_rows if r["status"] == "Analyzed"]
    analyzed_count = len(analyzed_rows)
    positive_count = sum(1 for r in analyzed_rows if r["sentiment_label"] == 1)
    negative_count = sum(1 for r in analyzed_rows if r["sentiment_label"] == 0)
    skipped_or_failed = total_records - analyzed_count
    duplicate_count = sum(1 for r in processed_rows if r["is_duplicate"])

    pos_pct = round((positive_count / analyzed_count) * 100, 2) if analyzed_count > 0 else 0.0
    neg_pct = round((negative_count / analyzed_count) * 100, 2) if analyzed_count > 0 else 0.0
    avg_conf = (
        round(sum(r["confidence"] for r in analyzed_rows if r["confidence"] is not None) / analyzed_count, 2)
        if analyzed_count > 0
        else 0.0
    )

    # Confidence distribution buckets
    buckets = [
        {"range": "50-60%", "min": 50, "max": 60, "count": 0},
        {"range": "60-70%", "min": 60, "max": 70, "count": 0},
        {"range": "70-80%", "min": 70, "max": 80, "count": 0},
        {"range": "80-90%", "min": 80, "max": 90, "count": 0},
        {"range": "90-100%", "min": 90, "max": 101, "count": 0},
    ]
    for r in analyzed_rows:
        c = r["confidence"] or 0.0
        for b in buckets:
            if b["min"] <= c < b["max"]:
                b["count"] += 1
                break

    summary = {
        "total_records": total_records,
        "valid_analyzed": analyzed_count,
        "positive_count": positive_count,
        "negative_count": negative_count,
        "skipped_or_invalid": skipped_or_failed,
        "duplicate_count": duplicate_count,
        "positive_percentage": pos_pct,
        "negative_percentage": neg_pct,
        "average_confidence": avg_conf,
        "processing_status": "Completed" if analyzed_count > 0 else "Completed (No Valid Reviews)",
        "confidence_distribution": [{"range": b["range"], "count": b["count"]} for b in buckets],
    }

    analysis_id = str(uuid.uuid4())
    payload = {
        "analysis_id": analysis_id,
        "filename": filename,
        "file_type": file_type,
        "review_column": review_column,
        "original_columns": original_columns,
        "summary": summary,
        "results": processed_rows,
    }
    analysis_store.set(analysis_id, payload)
    return payload


# ---------------------------------------------------------------------------
# Export Generators (CSV, Excel, PDF)
# ---------------------------------------------------------------------------


def build_export_dataframe(analysis: Dict[str, Any]) -> pd.DataFrame:
    """
    Build a DataFrame preserving all original dataset columns in order
    and appending prediction fields.
    """
    orig_cols: List[str] = analysis.get("original_columns", [])
    rows_out: List[Dict[str, Any]] = []

    for r in analysis["results"]:
        row_dict: Dict[str, Any] = {}
        orig_data = r.get("original_data", {})
        for col in orig_cols:
            row_dict[col] = orig_data.get(col, "")
        if not orig_cols:
            row_dict["original_review"] = r["original_review"]
        row_dict["cleaned_review"] = r["cleaned_review"]
        row_dict["predicted_sentiment"] = r["predicted_sentiment"] or ""
        row_dict["sentiment_label"] = r["sentiment_label"] if r["sentiment_label"] is not None else ""
        row_dict["confidence_percent"] = r["confidence"] if r["confidence"] is not None else ""
        row_dict["record_status"] = r["status"]
        row_dict["is_duplicate"] = r["is_duplicate"]
        rows_out.append(row_dict)

    return pd.DataFrame(rows_out)


def export_csv_bytes(analysis: Dict[str, Any]) -> bytes:
    df = build_export_dataframe(analysis)
    return df.to_csv(index=False).encode("utf-8-sig")


def export_excel_bytes(analysis: Dict[str, Any]) -> bytes:
    df = build_export_dataframe(analysis)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Sentiment Results")
        summary_items = [
            ("Source File", analysis["filename"]),
            ("File Type", analysis["file_type"].upper()),
            ("Total Records", analysis["summary"]["total_records"]),
            ("Analyzed Reviews", analysis["summary"]["valid_analyzed"]),
            ("Positive Reviews", analysis["summary"]["positive_count"]),
            ("Negative Reviews", analysis["summary"]["negative_count"]),
            ("Positive %", f"{analysis['summary']['positive_percentage']}%"),
            ("Negative %", f"{analysis['summary']['negative_percentage']}%"),
            ("Skipped / Invalid", analysis["summary"]["skipped_or_invalid"]),
            ("Duplicate Reviews", analysis["summary"]["duplicate_count"]),
            ("Average Confidence %", f"{analysis['summary']['average_confidence']}%"),
            ("Processing Status", analysis["summary"]["processing_status"]),
        ]
        pd.DataFrame(summary_items, columns=["Metric", "Value"]).to_excel(
            writer, index=False, sheet_name="Summary"
        )
    buf.seek(0)
    return buf.getvalue()


def export_pdf_bytes(analysis: Dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Heading1"],
        fontSize=18,
        textColor=colors.HexColor("#171d32"),
        spaceAfter=6,
    )
    subtitle_style = ParagraphStyle(
        "ReportSub",
        parent=styles["Normal"],
        fontSize=10,
        textColor=colors.HexColor("#5c6478"),
        spaceAfter=14,
    )
    section_style = ParagraphStyle(
        "SectionTitle",
        parent=styles["Heading2"],
        fontSize=13,
        textColor=colors.HexColor("#354477"),
        spaceBefore=10,
        spaceAfter=8,
    )
    cell_style = ParagraphStyle(
        "CellText",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
    )

    s = analysis["summary"]
    elements = [
        Paragraph("ReviewProdAI — Bulk Sentiment Analysis Report", title_style),
        Paragraph(
            f"Source File: <b>{analysis['filename']}</b> | Format: <b>{analysis['file_type'].upper()}</b> | Status: <b>{s['processing_status']}</b>",
            subtitle_style,
        ),
        Paragraph("Dataset Sentiment Summary", section_style),
    ]

    summary_table_data = [
        ["Metric", "Value", "Metric", "Value"],
        ["Total Uploaded Records", str(s["total_records"]), "Successfully Analyzed", str(s["valid_analyzed"])],
        ["Positive Reviews", f"{s['positive_count']} ({s['positive_percentage']}%)", "Negative Reviews", f"{s['negative_count']} ({s['negative_percentage']}%)"],
        ["Skipped / Invalid Records", str(s["skipped_or_invalid"]), "Duplicate Reviews", str(s["duplicate_count"])],
        ["Average Model Confidence", f"{s['average_confidence']}%", "Review Column", str(analysis.get("review_column") or "PDF Extracted")],
    ]
    summary_table = Table(summary_table_data, colWidths=[1.9 * inch, 1.5 * inch, 1.9 * inch, 1.5 * inch])
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#171d32")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d8deec")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f6f7fb")]),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(summary_table)
    elements.append(Spacer(1, 10))
    elements.append(
        Paragraph(
            "<i>Note: These statistics summarize model predictions on the uploaded dataset. Confidence scores represent class probability estimates and do not guarantee prediction correctness or represent test-set accuracy.</i>",
            subtitle_style,
        )
    )

    elements.append(Paragraph("Prediction Results (First 100 Records)", section_style))
    result_rows = [["#", "Review Excerpt", "Sentiment", "Confidence", "Status"]]
    for r in analysis["results"][:100]:
        excerpt = (r["original_review"] or "")[:160]
        if len(r["original_review"] or "") > 160:
            excerpt += "..."
        conf_str = f"{r['confidence']}%" if r["confidence"] is not None else "—"
        result_rows.append(
            [
                str(r["row_index"]),
                Paragraph(excerpt.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"), cell_style),
                r["predicted_sentiment"] or "—",
                conf_str,
                r["status"],
            ]
        )

    res_table = Table(
        result_rows,
        colWidths=[0.4 * inch, 3.6 * inch, 0.9 * inch, 0.85 * inch, 1.15 * inch],
        repeatRows=1,
    )
    res_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#354477")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e6f0")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f9faff")]),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(res_table)

    doc.build(elements)
    buf.seek(0)
    return buf.getvalue()
