import io
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.agents.product_intelligence_agent import (
    agent_result_store,
    build_agent_preview,
    execute_product_intelligence_pipeline,
    prepare_agent_upload,
)
from backend.services.file_extraction import validate_agent_file
from backend.services.report_generation import (
    export_agent_excel_bytes,
    export_agent_pdf_bytes,
    export_predictions_csv_bytes,
    export_products_csv_bytes,
)


class AgentAnalyzeRequest(BaseModel):
    upload_id: str = Field(..., min_length=1)
    review_column: Optional[str] = None
    product_column: Optional[str] = None
    product_id_column: Optional[str] = None
    description_column: Optional[str] = None
    price_column: Optional[str] = None
    rating_column: Optional[str] = None
    edited_products: Optional[List[Dict[str, Any]]] = None
    edited_reviews: Optional[List[Dict[str, Any]]] = None


def create_agent_router(model: Any, tfidf: Any) -> APIRouter:
    router = APIRouter(prefix="/agent", tags=["Product Intelligence Agent"])

    @router.post("/upload")
    async def agent_upload(file: UploadFile = File(...)):
        content = await file.read()
        safe_name, ext = validate_agent_file(file.filename or "", content, file.content_type or "")
        return prepare_agent_upload(safe_name, ext, content)

    @router.post("/preview")
    def agent_preview(request: AgentAnalyzeRequest):
        try:
            return build_agent_preview(
                upload_id=request.upload_id,
                review_column=request.review_column,
                product_column=request.product_column,
                product_id_column=request.product_id_column,
                description_column=request.description_column,
                price_column=request.price_column,
                rating_column=request.rating_column,
                edited_products=request.edited_products,
                edited_reviews=request.edited_reviews,
            )
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"Preview extraction failed: {str(err)}")

    @router.post("/analyze")
    def agent_analyze(request: AgentAnalyzeRequest):
        try:
            res = execute_product_intelligence_pipeline(
                upload_id=request.upload_id,
                model=model,
                tfidf=tfidf,
                review_column=request.review_column,
                product_column=request.product_column,
                product_id_column=request.product_id_column,
                description_column=request.description_column,
                price_column=request.price_column,
                rating_column=request.rating_column,
                edited_products=request.edited_products,
                edited_reviews=request.edited_reviews,
            )
            lean_reviews = [
                {k: v for k, v in r.items() if k != "original_data"}
                for r in res["reviews"]
            ]
            return {**res, "reviews": lean_reviews}
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))
        except Exception as err:
            raise HTTPException(status_code=500, detail=f"Agent analysis failed: {str(err)}")

    @router.get("/status/{analysis_id}")
    def agent_status(analysis_id: str):
        res = agent_result_store.get(analysis_id)
        if not res:
            raise HTTPException(status_code=404, detail="Analysis session expired or not found.")
        return {
            "analysis_id": res["analysis_id"],
            "filename": res["filename"],
            "stages": res["stages"],
            "dashboard": res["dashboard"],
        }

    @router.get("/results/{analysis_id}")
    def agent_results(analysis_id: str):
        res = agent_result_store.get(analysis_id)
        if not res:
            raise HTTPException(status_code=404, detail="Analysis results expired or not found.")
        return res

    @router.get("/download/{analysis_id}")
    def agent_download(
        analysis_id: str,
        format: str = Query("pdf", pattern="^(pdf|products_csv|predictions_csv|xlsx)$"),
    ):
        res = agent_result_store.get(analysis_id)
        if not res:
            raise HTTPException(status_code=404, detail="Analysis results expired or not found.")

        base_name = res["filename"].rsplit(".", 1)[0]

        if format == "products_csv":
            data = export_products_csv_bytes(res)
            return StreamingResponse(
                io.BytesIO(data),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{base_name}_product_intelligence.csv"'},
            )
        if format == "predictions_csv":
            data = export_predictions_csv_bytes(res)
            return StreamingResponse(
                io.BytesIO(data),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{base_name}_review_predictions.csv"'},
            )
        if format == "xlsx":
            data = export_agent_excel_bytes(res)
            return StreamingResponse(
                io.BytesIO(data),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": f'attachment; filename="{base_name}_intelligence_report.xlsx"'},
            )

        data = export_agent_pdf_bytes(res)
        return StreamingResponse(
            io.BytesIO(data),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{base_name}_intelligence_report.pdf"'},
        )

    return router
