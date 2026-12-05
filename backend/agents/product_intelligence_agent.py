import uuid
from typing import Any, Dict, List, Optional

from backend.agents.price_extraction_agent import (
    NOT_AVAILABLE,
    detect_csv_price_columns,
    extract_price_from_csv_row,
    extract_price_from_pdf_text,
)
from backend.agents.product_identification_agent import (
    UNKNOWN_PRODUCT_LABEL,
    detect_csv_product_columns,
    identify_products_from_csv,
    identify_products_from_pdf_pages,
)
from backend.agents.rating_extraction_agent import (
    detect_csv_rating_column,
    extract_rating_from_pdf_text,
    parse_rating_value,
)
from backend.agents.review_extraction_agent import (
    detect_csv_review_columns,
    extract_reviews_from_csv,
    extract_reviews_from_pdf_sections,
)
from backend.bulk_analysis import BoundedTTLStore, _safe_cell_value
from backend.preprocessing import clean_text
from backend.services.file_extraction import extract_csv_dataset, extract_pdf_pages
from backend.services.product_analysis import (
    aggregate_product_intelligence,
    predict_review_sentiments,
)

agent_upload_store = BoundedTTLStore()
agent_result_store = BoundedTTLStore()


def _init_stages(validation_status: str = "Completed") -> List[Dict[str, str]]:
    return [
        {"id": "validation", "label": "File validation", "status": validation_status},
        {"id": "product_identification", "label": "Product identification", "status": "Pending"},
        {"id": "review_extraction", "label": "Review extraction", "status": "Pending"},
        {"id": "price_extraction", "label": "Price extraction", "status": "Pending"},
        {"id": "rating_extraction", "label": "Rating extraction", "status": "Pending"},
        {"id": "sentiment_prediction", "label": "Sentiment prediction", "status": "Pending"},
        {"id": "report_generation", "label": "Report generation", "status": "Pending"},
    ]


def _set_stage(stages: List[Dict[str, str]], stage_id: str, status: str) -> None:
    for s in stages:
        if s["id"] == stage_id:
            s["status"] = status
            break


def prepare_agent_upload(filename: str, ext: str, content: bytes) -> Dict[str, Any]:
    """
    Stage 1-5 preview extraction for Product Intelligence Agent.
    Extracts products, reviews, prices, and ratings for user inspection/correction.
    """
    upload_id = str(uuid.uuid4())
    stages = _init_stages("Completed")

    if ext == ".csv":
        ds = extract_csv_dataset(content)
        df = ds["df"]
        prod_cols = detect_csv_product_columns(df)
        rev_cols = detect_csv_review_columns(df)
        price_cols = detect_csv_price_columns(df)
        rating_col = detect_csv_rating_column(df)

        _set_stage(stages, "product_identification", "Completed" if prod_cols["suggested_product_column"] else "Partially completed")
        _set_stage(stages, "review_extraction", "Completed" if rev_cols["suggested_review_column"] else "Partially completed")
        _set_stage(stages, "price_extraction", "Completed" if price_cols["price_column"] else "Partially completed")
        _set_stage(stages, "rating_extraction", "Completed" if rating_col else "Partially completed")

        agent_upload_store.set(
            upload_id,
            {
                "upload_id": upload_id,
                "filename": filename,
                "file_size_bytes": len(content),
                "file_type": "csv",
                "df": df,
                "columns": ds["columns"],
                "stages": stages,
            },
        )

        return {
            "upload_id": upload_id,
            "filename": filename,
            "file_size_bytes": len(content),
            "file_type": "csv",
            "total_records": ds["total_records"],
            "columns": ds["columns"],
            "detected_columns": {
                **prod_cols,
                **rev_cols,
                **price_cols,
                "rating_column": rating_col,
            },
            "preview_rows": ds["preview_rows"],
            "pdf_preview": None,
            "stages": stages,
        }

    # PDF upload
    pdf_data = extract_pdf_pages(content)
    sections = identify_products_from_pdf_pages(pdf_data["pages"], filename)
    _set_stage(
        stages,
        "product_identification",
        "Completed" if any(s["extraction_status"] == "Extracted successfully" for s in sections) else "Partially completed",
    )

    reviews = extract_reviews_from_pdf_sections(sections, filename)
    _set_stage(stages, "review_extraction", "Completed" if reviews else "Failed")

    # Extract price & rating per section
    section_prices: List[Dict[str, Any]] = []
    section_ratings: List[Dict[str, Any]] = []
    for sec in sections:
        sec_full_text = "\n".join(sec.get("metadata_lines", []) + sec.get("lines", []))
        section_prices.append(extract_price_from_pdf_text(sec_full_text))
        section_ratings.append(extract_rating_from_pdf_text(sec_full_text))

    _set_stage(
        stages,
        "price_extraction",
        "Completed" if any(p["extraction_status"] == "Extracted successfully" for p in section_prices) else "Partially completed",
    )
    _set_stage(
        stages,
        "rating_extraction",
        "Completed" if any(r["extraction_status"] == "Extracted successfully" for r in section_ratings) else "Partially completed",
    )

    # Build editable preview items
    preview_products = [
        {
            "section_index": i,
            "product_name": sec["product_name"],
            "product_id": sec["product_id"],
            "description": sec["description"],
            "price": section_prices[i]["price"],
            "currency": section_prices[i]["currency"],
            "original_price": section_prices[i]["original_price"],
            "discounted_price": section_prices[i]["discounted_price"],
            "discount_percentage": section_prices[i]["discount_percentage"],
            "price_candidates": section_prices[i]["candidates"],
            "price_extraction_status": section_prices[i]["extraction_status"],
            "rating": section_ratings[i]["raw"],
            "rating_numeric": section_ratings[i]["numeric"],
            "rating_extraction_status": section_ratings[i]["extraction_status"],
            "pages": sec["pages"],
            "extraction_method": sec["extraction_method"],
        }
        for i, sec in enumerate(sections)
    ]

    agent_upload_store.set(
        upload_id,
        {
            "upload_id": upload_id,
            "filename": filename,
            "file_size_bytes": len(content),
            "file_type": "pdf",
            "sections": sections,
            "preview_products": preview_products,
            "extracted_reviews": reviews,
            "pdf_info": {
                "page_count": pdf_data["page_count"],
                "text_pages": pdf_data["text_pages"],
                "ocr_pages": pdf_data["ocr_pages"],
            },
            "stages": stages,
        },
    )

    return {
        "upload_id": upload_id,
        "filename": filename,
        "file_size_bytes": len(content),
        "file_type": "pdf",
        "total_records": len(reviews),
        "columns": [],
        "detected_columns": None,
        "preview_rows": [],
        "pdf_preview": {
            "pdf_info": {
                "page_count": pdf_data["page_count"],
                "text_pages": pdf_data["text_pages"],
                "ocr_pages": pdf_data["ocr_pages"],
            },
            "products": preview_products,
            "reviews": reviews,
        },
        "stages": stages,
    }


def build_agent_preview(
    upload_id: str,
    review_column: Optional[str] = None,
    product_column: Optional[str] = None,
    product_id_column: Optional[str] = None,
    description_column: Optional[str] = None,
    price_column: Optional[str] = None,
    rating_column: Optional[str] = None,
    edited_products: Optional[List[Dict[str, Any]]] = None,
    edited_reviews: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Run Product, Review, Price, and Rating extraction agents (without ML prediction)
    to produce the structured 6-column verification table:
    ProductName, ProductPrice, ProductRating, ProductReview, SourceReference, ExtractionStatus.
    """
    stored = agent_upload_store.get(upload_id)
    if not stored:
        raise ValueError("Upload session expired or not found. Please upload the file again.")

    filename = stored["filename"]
    file_type = stored["file_type"]
    stages = _init_stages("Completed")
    structured_rows: List[Dict[str, Any]] = []
    products_seen = set()
    valid_count = 0
    skipped_count = 0

    if file_type == "csv":
        df = stored["df"]
        if not review_column or review_column not in df.columns:
            raise ValueError("Please select a valid review text column.")

        row_products = identify_products_from_csv(
            df, filename, product_column=product_column,
            product_id_column=product_id_column, description_column=description_column,
        )
        extracted_reviews = extract_reviews_from_csv(df, review_column, filename)
        price_col_map = detect_csv_price_columns(df)
        if price_column and price_column in df.columns:
            price_col_map["price_column"] = price_column
        has_rating_col = bool(rating_column and rating_column in df.columns)

        for idx, (_, row) in enumerate(df.iterrows()):
            prod_info = row_products[idx]
            rev_info = extracted_reviews[idx]
            price_info = extract_price_from_csv_row(row, price_col_map)
            rating_info = (
                parse_rating_value(_safe_cell_value(row[rating_column]))
                if has_rating_col
                else {"raw": NOT_AVAILABLE, "numeric": None, "extraction_status": "Not available"}
            )

            pname = prod_info["product_name"]
            products_seen.add(pname)
            is_valid = rev_info["record_status"] == "Valid"
            if is_valid:
                valid_count += 1
            else:
                skipped_count += 1

            price_display = (
                f"{price_info['price']} ({price_info['currency']})"
                if price_info["price"] != NOT_AVAILABLE and price_info["currency"] != NOT_AVAILABLE
                else price_info["price"]
            )
            ext_status = "Extracted successfully" if is_valid else rev_info["record_status"]

            structured_rows.append(
                {
                    "row_index": idx + 1,
                    "ProductName": pname,
                    "ProductPrice": price_display,
                    "ProductRating": rating_info["raw"],
                    "ProductReview": rev_info["original_review"] or NOT_AVAILABLE,
                    "SourceReference": f"{filename} • Row {idx + 1} ({review_column})",
                    "ExtractionStatus": ext_status,
                    "is_valid": is_valid,
                }
            )
    else:
        prod_source = edited_products if edited_products is not None else stored["preview_products"]
        rev_source = edited_reviews if edited_reviews is not None else stored["extracted_reviews"]
        sec_map = {p.get("section_index", i): p for i, p in enumerate(prod_source)}

        for idx, r in enumerate(rev_source, start=1):
            sec = sec_map.get(r.get("section_index", 0), {})
            pname = (r.get("product_name") or sec.get("product_name") or UNKNOWN_PRODUCT_LABEL).strip()
            products_seen.add(pname)
            price_val = (sec.get("price") or NOT_AVAILABLE).strip()
            curr_val = (sec.get("currency") or NOT_AVAILABLE).strip()
            price_display = (
                f"{price_val} ({curr_val})"
                if price_val != NOT_AVAILABLE and curr_val != NOT_AVAILABLE
                else price_val
            )
            rating_val = (sec.get("rating") or NOT_AVAILABLE).strip()
            rev_text = (r.get("original_review") or r.get("text") or "").strip()
            cleaned = clean_text(rev_text) if rev_text else ""
            is_valid = bool(cleaned)
            if is_valid:
                valid_count += 1
            else:
                skipped_count += 1
            page_num = r.get("source", {}).get("page", 1)

            structured_rows.append(
                {
                    "row_index": idx,
                    "ProductName": pname,
                    "ProductPrice": price_display,
                    "ProductRating": rating_val,
                    "ProductReview": rev_text or NOT_AVAILABLE,
                    "SourceReference": f"{filename} • Page {page_num}",
                    "ExtractionStatus": "Extracted successfully" if is_valid else "Skipped (No Usable Text)",
                    "is_valid": is_valid,
                }
            )

    _set_stage(stages, "product_identification", "Completed")
    _set_stage(stages, "review_extraction", "Completed" if valid_count > 0 else "Partially completed")
    _set_stage(stages, "price_extraction", "Completed")
    _set_stage(stages, "rating_extraction", "Completed")

    return {
        "upload_id": upload_id,
        "filename": filename,
        "file_type": file_type,
        "stages": stages,
        "counts": {
            "total_records": len(structured_rows),
            "products_identified": len(products_seen),
            "valid_reviews": valid_count,
            "skipped_reviews": skipped_count,
        },
        "structured_rows": structured_rows,
    }


def execute_product_intelligence_pipeline(
    upload_id: str,
    model: Any,
    tfidf: Any,
    review_column: Optional[str] = None,
    product_column: Optional[str] = None,
    product_id_column: Optional[str] = None,
    description_column: Optional[str] = None,
    price_column: Optional[str] = None,
    rating_column: Optional[str] = None,
    edited_products: Optional[List[Dict[str, Any]]] = None,
    edited_reviews: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Execute full 7-stage Product Intelligence Agent pipeline and store results."""
    stored = agent_upload_store.get(upload_id)
    if not stored:
        raise ValueError("Upload session expired or not found. Please upload the file again.")

    analysis_id = str(uuid.uuid4())
    stages = _init_stages("Completed")
    filename = stored["filename"]
    file_type = stored["file_type"]

    products_meta: Dict[str, Dict[str, Any]] = {}
    reviews_list: List[Dict[str, Any]] = []
    original_columns: List[str] = []

    if file_type == "csv":
        df = stored["df"]
        original_columns = list(df.columns)
        if not review_column or review_column not in df.columns:
            raise ValueError("Please select a valid review text column before running analysis.")

        # Stage 2: Product Identification
        _set_stage(stages, "product_identification", "Processing")
        row_products = identify_products_from_csv(
            df,
            filename,
            product_column=product_column,
            product_id_column=product_id_column,
            description_column=description_column,
        )
        has_named_products = any(p["extraction_status"] == "Extracted successfully" for p in row_products)
        _set_stage(stages, "product_identification", "Completed" if has_named_products else "Partially completed")

        # Stage 3: Review Extraction
        _set_stage(stages, "review_extraction", "Processing")
        extracted_reviews = extract_reviews_from_csv(df, review_column, filename)
        _set_stage(stages, "review_extraction", "Completed" if extracted_reviews else "Failed")

        # Stage 4 & 5: Price & Rating Extraction
        _set_stage(stages, "price_extraction", "Processing")
        _set_stage(stages, "rating_extraction", "Processing")
        price_col_map = detect_csv_price_columns(df)
        if price_column and price_column in df.columns:
            price_col_map["price_column"] = price_column

        any_price = False
        any_rating = False
        has_rating_col = bool(rating_column and rating_column in df.columns)

        for idx, (_, row) in enumerate(df.iterrows()):
            prod_info = row_products[idx]
            rev_info = extracted_reviews[idx]
            price_info = extract_price_from_csv_row(row, price_col_map)
            rating_info = parse_rating_value(_safe_cell_value(row[rating_column])) if has_rating_col else {
                "raw": NOT_AVAILABLE,
                "numeric": None,
                "extraction_status": "Not available",
            }

            if price_info["price"] != NOT_AVAILABLE:
                any_price = True
            if rating_info["raw"] != NOT_AVAILABLE:
                any_rating = True

            pname = prod_info["product_name"]
            if pname not in products_meta:
                products_meta[pname] = {
                    "product_id": prod_info["product_id"],
                    "description": prod_info["description"],
                    "extraction_status": prod_info["extraction_status"],
                    "price": price_info["price"],
                    "currency": price_info["currency"],
                    "original_price": price_info["original_price"],
                    "discounted_price": price_info["discounted_price"],
                    "discount_percentage": price_info["discount_percentage"],
                    "price_candidates": price_info["candidates"],
                    "price_extraction_status": price_info["extraction_status"],
                    "rating": rating_info["raw"],
                    "rating_extraction_status": rating_info["extraction_status"],
                    "sources": [prod_info["source"]],
                }
            elif products_meta[pname]["price"] == NOT_AVAILABLE and price_info["price"] != NOT_AVAILABLE:
                products_meta[pname]["price"] = price_info["price"]
                products_meta[pname]["currency"] = price_info["currency"]
                products_meta[pname]["price_extraction_status"] = price_info["extraction_status"]

            orig_data = {col: _safe_cell_value(row[col]) for col in original_columns}
            reviews_list.append(
                {
                    **rev_info,
                    "product_name": pname,
                    "price": price_info["price"],
                    "currency": price_info["currency"],
                    "rating_raw": rating_info["raw"],
                    "rating_numeric": rating_info["numeric"],
                    "original_data": orig_data,
                }
            )

        _set_stage(stages, "price_extraction", "Completed" if any_price else "Partially completed")
        _set_stage(stages, "rating_extraction", "Completed" if any_rating else "Partially completed")

    else:
        # PDF analysis (supports user corrections from preview)
        original_columns = ["page", "product_name", "price", "rating"]
        prod_source = edited_products if edited_products is not None else stored["preview_products"]
        rev_source = edited_reviews if edited_reviews is not None else stored["extracted_reviews"]

        _set_stage(stages, "product_identification", "Completed" if prod_source else "Partially completed")
        _set_stage(stages, "review_extraction", "Completed" if rev_source else "Failed")

        any_price = False
        any_rating = False
        sec_map: Dict[int, Dict[str, Any]] = {}
        for p in prod_source:
            sec_idx = p.get("section_index", len(sec_map))
            pname = (p.get("product_name") or "").strip() or UNKNOWN_PRODUCT_LABEL
            price_val = (p.get("price") or "").strip() or NOT_AVAILABLE
            curr_val = (p.get("currency") or "").strip() or NOT_AVAILABLE
            rating_val = (p.get("rating") or "").strip() or NOT_AVAILABLE
            if price_val != NOT_AVAILABLE:
                any_price = True
            if rating_val != NOT_AVAILABLE:
                any_rating = True

            meta = {
                "product_id": p.get("product_id") or NOT_AVAILABLE,
                "description": p.get("description") or NOT_AVAILABLE,
                "extraction_status": "Extracted successfully" if pname != UNKNOWN_PRODUCT_LABEL else "Not available",
                "price": price_val,
                "currency": curr_val,
                "original_price": p.get("original_price") or NOT_AVAILABLE,
                "discounted_price": p.get("discounted_price") or NOT_AVAILABLE,
                "discount_percentage": p.get("discount_percentage") or NOT_AVAILABLE,
                "price_candidates": p.get("price_candidates", []),
                "price_extraction_status": p.get("price_extraction_status") or ("Extracted successfully" if price_val != NOT_AVAILABLE else "Not available"),
                "rating": rating_val,
                "rating_numeric": p.get("rating_numeric"),
                "rating_extraction_status": "Extracted successfully" if rating_val != NOT_AVAILABLE else "Not available",
                "sources": [{"filename": filename, "pages": p.get("pages", [1])}],
            }
            sec_map[sec_idx] = {"product_name": pname, **meta}
            products_meta[pname] = meta

        for idx, r in enumerate(rev_source, start=1):
            sec_idx = r.get("section_index", 0)
            sec_info = sec_map.get(sec_idx, {})
            pname = (r.get("product_name") or sec_info.get("product_name") or UNKNOWN_PRODUCT_LABEL).strip()
            if pname not in products_meta:
                products_meta[pname] = {
                    "product_id": NOT_AVAILABLE,
                    "description": NOT_AVAILABLE,
                    "extraction_status": "Not available",
                    "price": NOT_AVAILABLE,
                    "currency": NOT_AVAILABLE,
                    "original_price": NOT_AVAILABLE,
                    "discounted_price": NOT_AVAILABLE,
                    "discount_percentage": NOT_AVAILABLE,
                    "price_candidates": [],
                    "price_extraction_status": "Not available",
                    "rating": NOT_AVAILABLE,
                    "rating_extraction_status": "Not available",
                    "sources": [{"filename": filename, "page": r.get("source", {}).get("page", 1)}],
                }
            raw_text = (r.get("original_review") or r.get("text") or "").strip()
            cleaned = clean_text(raw_text) if raw_text else ""
            rec_status = "Valid" if cleaned else "Skipped (No Usable Text)"
            page_num = r.get("source", {}).get("page", 1)

            reviews_list.append(
                {
                    "row_index": idx,
                    "product_name": pname,
                    "review_title": None,
                    "original_review": raw_text,
                    "cleaned_review": cleaned,
                    "extraction_status": "Extracted successfully" if cleaned else "Not available",
                    "record_status": rec_status,
                    "is_duplicate": False,
                    "price": products_meta[pname]["price"],
                    "currency": products_meta[pname]["currency"],
                    "rating_raw": products_meta[pname]["rating"],
                    "rating_numeric": products_meta[pname].get("rating_numeric"),
                    "source": r.get("source") or {"filename": filename, "page": page_num},
                    "original_data": {
                        "page": page_num,
                        "product_name": pname,
                        "price": products_meta[pname]["price"],
                        "rating": products_meta[pname]["rating"],
                    },
                }
            )

        _set_stage(stages, "price_extraction", "Completed" if any_price else "Partially completed")
        _set_stage(stages, "rating_extraction", "Completed" if any_rating else "Partially completed")

    # Stage 6: Sentiment Prediction (existing model & TF-IDF)
    _set_stage(stages, "sentiment_prediction", "Processing")
    reviews_list = predict_review_sentiments(reviews_list, model, tfidf)
    analyzed_any = any(r.get("status") == "Analyzed" for r in reviews_list)
    _set_stage(stages, "sentiment_prediction", "Completed" if analyzed_any else "Partially completed")

    # Stage 7: Report Generation & Aggregation
    _set_stage(stages, "report_generation", "Processing")
    agg = aggregate_product_intelligence(products_meta, reviews_list)
    _set_stage(stages, "report_generation", "Completed")

    result_payload = {
        "analysis_id": analysis_id,
        "filename": filename,
        "file_type": file_type,
        "original_columns": original_columns,
        "stages": stages,
        "dashboard": agg["dashboard"],
        "products": agg["products"],
        "reviews": reviews_list,
    }
    agent_result_store.set(analysis_id, result_payload)
    return result_payload
