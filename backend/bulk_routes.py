import io
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.bulk_analysis import (
    MAX_FILE_SIZE_BYTES,
    MAX_RECORDS,
    _safe_cell_value,
    analysis_store,
    compute_column_record_counts,
    detect_review_columns,
    export_csv_bytes,
    export_excel_bytes,
    export_pdf_bytes,
    extract_pdf_reviews,
    parse_tabular_file,
    run_batch_analysis,
    upload_store,
    validate_file,
)


class EditedPdfReview(BaseModel):
    id: Optional[int] = None
    page: int = 1
    extraction_method: str = "text"
    text: str = ""


class BulkAnalyzeRequest(BaseModel):
    upload_id: str = Field(..., min_length=1)
    review_column: Optional[str] = None
    edited_reviews: Optional[List[EditedPdfReview]] = None


def create_bulk_router(model: Any, tfidf: Any) -> APIRouter:
    router = APIRouter(tags=["Bulk Review Analysis"])

    @router.post("/bulk-upload")
    async def bulk_upload(file: UploadFile = File(...)):
        content = await file.read()
        safe_name, ext = validate_file(file.filename, content)
        file_type = ext.lstrip(".")
        upload_id = str(uuid.uuid4())

        if ext in (".csv", ".xlsx"):
            df = parse_tabular_file(content, ext)
            columns = list(df.columns)
            suggested_col, ambiguous, column_stats = detect_review_columns(df)
            summary_counts = compute_column_record_counts(df, suggested_col)

            preview_df = df.head(10)
            preview_rows = [
                {col: _safe_cell_value(row[col]) for col in columns}
                for _, row in preview_df.iterrows()
            ]

            upload_store.set(
                upload_id,
                {
                    "upload_id": upload_id,
                    "filename": safe_name,
                    "file_size_bytes": len(content),
                    "file_type": file_type,
                    "df": df,
                    "columns": columns,
                },
            )

            return {
                "upload_id": upload_id,
                "filename": safe_name,
                "file_size_bytes": len(content),
                "file_type": file_type,
                "total_records": len(df),
                "columns": columns,
                "suggested_column": suggested_col,
                "ambiguous_column": ambiguous,
                "column_stats": column_stats,
                "summary_counts": summary_counts,
                "preview_rows": preview_rows,
                "extracted_reviews": None,
                "pdf_info": None,
                "max_records": MAX_RECORDS,
                "max_file_size_mb": MAX_FILE_SIZE_BYTES // (1024 * 1024),
            }

        # PDF upload
        pdf_data = extract_pdf_reviews(content)
        extracted = pdf_data["extracted_reviews"]

        upload_store.set(
            upload_id,
            {
                "upload_id": upload_id,
                "filename": safe_name,
                "file_size_bytes": len(content),
                "file_type": "pdf",
                "extracted_reviews": extracted,
                "pdf_info": {
                    "page_count": pdf_data["page_count"],
                    "text_pages": pdf_data["text_pages"],
                    "ocr_pages": pdf_data["ocr_pages"],
                },
            },
        )

        return {
            "upload_id": upload_id,
            "filename": safe_name,
            "file_size_bytes": len(content),
            "file_type": "pdf",
            "total_records": len(extracted),
            "columns": [],
            "suggested_column": None,
            "ambiguous_column": False,
            "column_stats": [],
            "summary_counts": {
                "total_records": len(extracted),
                "valid_reviews": len(extracted),
                "missing_or_empty": 0,
                "invalid_no_text": 0,
                "duplicate_reviews": 0,
            },
            "preview_rows": [],
            "extracted_reviews": extracted,
            "pdf_info": {
                "page_count": pdf_data["page_count"],
                "text_pages": pdf_data["text_pages"],
                "ocr_pages": pdf_data["ocr_pages"],
            },
            "max_records": MAX_RECORDS,
            "max_file_size_mb": MAX_FILE_SIZE_BYTES // (1024 * 1024),
        }

    @router.get("/bulk-upload/{upload_id}/column-stats")
    def get_column_stats(upload_id: str, column: str = Query(..., min_length=1)):
        stored = upload_store.get(upload_id)
        if not stored:
            raise HTTPException(
                status_code=404,
                detail="Upload session expired or not found. Please re-upload the file.",
            )
        if stored["file_type"] == "pdf":
            raise HTTPException(status_code=400, detail="Column stats apply only to CSV/Excel datasets.")

        df = stored["df"]
        if column not in df.columns:
            raise HTTPException(status_code=400, detail=f"Column '{column}' not found in dataset.")

        return {
            "upload_id": upload_id,
            "column": column,
            "summary_counts": compute_column_record_counts(df, column),
        }

    @router.post("/bulk-analyze")
    def bulk_analyze(request: BulkAnalyzeRequest):
        stored = upload_store.get(request.upload_id)
        if not stored:
            raise HTTPException(
                status_code=404,
                detail="Upload session expired or not found. Please upload the file again.",
            )

        file_type = stored["file_type"]
        filename = stored["filename"]

        if file_type in ("csv", "xlsx"):
            df = stored["df"]
            columns = stored["columns"]
            review_col = request.review_column

            if not review_col:
                raise HTTPException(
                    status_code=400,
                    detail="Please select the review text column before analyzing.",
                )
            if review_col not in columns:
                raise HTTPException(
                    status_code=400,
                    detail=f"Selected review column '{review_col}' does not exist in the dataset.",
                )

            records: List[Dict[str, Any]] = []
            for idx, (_, row) in enumerate(df.iterrows(), start=1):
                orig_data = {col: _safe_cell_value(row[col]) for col in columns}
                records.append(
                    {
                        "row_index": idx,
                        "original_data": orig_data,
                        "raw_text": row[review_col],
                    }
                )

            result_payload = run_batch_analysis(
                records=records,
                model=model,
                tfidf=tfidf,
                original_columns=columns,
                review_column=review_col,
                filename=filename,
                file_type=file_type,
            )
            return result_payload

        # PDF analysis (using user-edited reviews if provided, otherwise extracted)
        source_reviews = (
            [r.model_dump() for r in request.edited_reviews]
            if request.edited_reviews is not None
            else stored.get("extracted_reviews", [])
        )
        if not source_reviews:
            raise HTTPException(
                status_code=400,
                detail="No reviews available to analyze from this PDF.",
            )
        if len(source_reviews) > MAX_RECORDS:
            raise HTTPException(
                status_code=400,
                detail=f"Too many reviews ({len(source_reviews)}). Maximum allowed is {MAX_RECORDS}.",
            )

        records = []
        for idx, item in enumerate(source_reviews, start=1):
            text_val = item.get("text", "")
            records.append(
                {
                    "row_index": idx,
                    "original_data": {
                        "page": item.get("page", 1),
                        "extraction_method": item.get("extraction_method", "text"),
                        "original_review": text_val,
                    },
                    "raw_text": text_val,
                }
            )

        result_payload = run_batch_analysis(
            records=records,
            model=model,
            tfidf=tfidf,
            original_columns=["page", "extraction_method", "original_review"],
            review_column=None,
            filename=filename,
            file_type="pdf",
        )
        return result_payload

    @router.get("/bulk-results/{analysis_id}")
    def get_bulk_results(
        analysis_id: str,
        search: Optional[str] = Query(None),
        sentiment: Optional[str] = Query(None),
        status: Optional[str] = Query(None),
        page: int = Query(1, ge=1),
        page_size: int = Query(50, ge=1, le=500),
    ):
        analysis = analysis_store.get(analysis_id)
        if not analysis:
            raise HTTPException(
                status_code=404,
                detail="Analysis results expired or not found. Please run the analysis again.",
            )

        rows = analysis["results"]
        if search:
            q = search.strip().lower()
            rows = [
                r
                for r in rows
                if q in (r["original_review"] or "").lower()
                or q in (r["cleaned_review"] or "").lower()
            ]
        if sentiment and sentiment.lower() in ("positive", "negative"):
            target = sentiment.capitalize()
            rows = [r for r in rows if r["predicted_sentiment"] == target]
        if status:
            st = status.strip().lower()
            if st == "analyzed":
                rows = [r for r in rows if r["status"] == "Analyzed"]
            elif st == "skipped":
                rows = [r for r in rows if r["status"] != "Analyzed"]

        total_filtered = len(rows)
        start = (page - 1) * page_size
        end = start + page_size

        return {
            "analysis_id": analysis["analysis_id"],
            "filename": analysis["filename"],
            "file_type": analysis["file_type"],
            "review_column": analysis.get("review_column"),
            "summary": analysis["summary"],
            "total_filtered": total_filtered,
            "page": page,
            "page_size": page_size,
            "results": rows[start:end],
        }

    @router.get("/bulk-download/{analysis_id}")
    def download_bulk_results(
        analysis_id: str,
        format: str = Query("csv", pattern="^(csv|xlsx|pdf)$"),
    ):
        analysis = analysis_store.get(analysis_id)
        if not analysis:
            raise HTTPException(
                status_code=404,
                detail="Analysis results expired or not found. Please run the analysis again.",
            )

        base_name = analysis["filename"].rsplit(".", 1)[0]

        if format == "csv":
            data = export_csv_bytes(analysis)
            return StreamingResponse(
                io.BytesIO(data),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{base_name}_sentiment_results.csv"'},
            )
        if format == "xlsx":
            data = export_excel_bytes(analysis)
            return StreamingResponse(
                io.BytesIO(data),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": f'attachment; filename="{base_name}_sentiment_results.xlsx"'},
            )

        data = export_pdf_bytes(analysis)
        return StreamingResponse(
            io.BytesIO(data),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{base_name}_sentiment_report.pdf"'},
        )

    return router
