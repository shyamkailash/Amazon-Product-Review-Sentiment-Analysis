import io
from typing import Any, Dict, List

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def build_products_dataframe(analysis: Dict[str, Any]) -> pd.DataFrame:
    """Build product-level summary DataFrame for CSV/Excel export."""
    rows: List[Dict[str, Any]] = []
    for p in analysis["products"]:
        themes_str = ", ".join(
            f"{t['theme']} ({t['mention_count']})" for t in p.get("feedback_themes", [])
        ) or "None detected"
        rows.append(
            {
                "product_name": p["product_name"],
                "product_id": p["product_id"],
                "description": p["description"],
                "price": p["price"],
                "currency": p["currency"],
                "original_price": p["original_price"],
                "discounted_price": p["discounted_price"],
                "discount_percentage": p["discount_percentage"],
                "price_extraction_status": p["price_extraction_status"],
                "customer_rating": p["customer_rating"],
                "rating_extraction_status": p["rating_extraction_status"],
                "total_reviews": p["total_reviews"],
                "valid_reviews": p["valid_reviews"],
                "skipped_or_missing": p["skipped_or_missing"],
                "positive_reviews": p["positive_reviews"],
                "negative_reviews": p["negative_reviews"],
                "positive_percentage": p["positive_percentage"],
                "negative_percentage": p["negative_percentage"],
                "average_confidence": p["average_confidence"],
                "feedback_themes": themes_str,
            }
        )
    return pd.DataFrame(rows)


def build_predictions_dataframe(analysis: Dict[str, Any]) -> pd.DataFrame:
    """Build review-level predictions DataFrame preserving source columns where available."""
    orig_cols: List[str] = analysis.get("original_columns", [])
    rows: List[Dict[str, Any]] = []

    for r in analysis["reviews"]:
        row_dict: Dict[str, Any] = {}
        orig_data = r.get("original_data") or {}
        for col in orig_cols:
            row_dict[col] = orig_data.get(col, "")
        row_dict["identified_product"] = r["product_name"]
        row_dict["extracted_price"] = r.get("price", "")
        row_dict["extracted_rating"] = r.get("rating_raw", "")
        row_dict["original_review"] = r["original_review"]
        row_dict["cleaned_review"] = r["cleaned_review"]
        row_dict["predicted_sentiment"] = r.get("predicted_sentiment") or ""
        row_dict["sentiment_label"] = r["sentiment_label"] if r.get("sentiment_label") is not None else ""
        row_dict["confidence_percent"] = r["confidence"] if r.get("confidence") is not None else ""
        row_dict["record_status"] = r.get("status", "")
        row_dict["source_reference"] = str(r.get("source", ""))
        rows.append(row_dict)

    return pd.DataFrame(rows)


def export_products_csv_bytes(analysis: Dict[str, Any]) -> bytes:
    return build_products_dataframe(analysis).to_csv(index=False).encode("utf-8-sig")


def export_predictions_csv_bytes(analysis: Dict[str, Any]) -> bytes:
    return build_predictions_dataframe(analysis).to_csv(index=False).encode("utf-8-sig")


def export_agent_excel_bytes(analysis: Dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    d = analysis["dashboard"]
    overview_rows = [
        ("Source File", analysis["filename"]),
        ("File Format", analysis["file_type"].upper()),
        ("Identified Products", d["identified_products"]),
        ("Extracted Reviews", d["total_extracted_reviews"]),
        ("Valid Analyzed Reviews", d["valid_reviews"]),
        ("Positive Reviews", d["total_positive"]),
        ("Negative Reviews", d["total_negative"]),
        ("Products With Prices", d["products_with_prices"]),
        ("Products With Ratings", d["products_with_ratings"]),
    ]

    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame(overview_rows, columns=["Metric", "Value"]).to_excel(
            writer, index=False, sheet_name="Overview"
        )
        build_products_dataframe(analysis).to_excel(
            writer, index=False, sheet_name="Products Summary"
        )
        build_predictions_dataframe(analysis).to_excel(
            writer, index=False, sheet_name="Review Predictions"
        )
    buf.seek(0)
    return buf.getvalue()


def export_agent_pdf_bytes(analysis: Dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.55 * inch,
        rightMargin=0.55 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AgentTitle",
        parent=styles["Heading1"],
        fontSize=17,
        textColor=colors.HexColor("#171d32"),
        spaceAfter=6,
    )
    sub_style = ParagraphStyle(
        "AgentSub",
        parent=styles["Normal"],
        fontSize=9.5,
        textColor=colors.HexColor("#5c6478"),
        spaceAfter=12,
    )
    sec_style = ParagraphStyle(
        "AgentSec",
        parent=styles["Heading2"],
        fontSize=12.5,
        textColor=colors.HexColor("#354477"),
        spaceBefore=10,
        spaceAfter=6,
    )
    cell_style = ParagraphStyle("AgentCell", parent=styles["Normal"], fontSize=8, leading=10)

    d = analysis["dashboard"]
    elements = [
        Paragraph("ReviewProdAI — Product Intelligence Agent Report", title_style),
        Paragraph(
            f"Source File: <b>{analysis['filename']}</b> | Format: <b>{analysis['file_type'].upper()}</b>",
            sub_style,
        ),
        Paragraph("Executive Overview", sec_style),
    ]

    ov_data = [
        ["Metric", "Value", "Metric", "Value"],
        ["Identified Products", str(d["identified_products"]), "Extracted Reviews", str(d["total_extracted_reviews"])],
        ["Valid Analyzed Reviews", str(d["valid_reviews"]), "Positive / Negative", f"{d['total_positive']} / {d['total_negative']}"],
        ["Products With Prices", str(d["products_with_prices"]), "Products With Ratings", str(d["products_with_ratings"])],
    ]
    ov_table = Table(ov_data, colWidths=[1.8 * inch, 1.5 * inch, 1.8 * inch, 1.5 * inch])
    ov_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#171d32")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#d8deec")),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(ov_table)
    elements.append(Spacer(1, 8))
    elements.append(
        Paragraph(
            "<i>Disclaimer: Product names, prices, and customer ratings are extracted strictly from the uploaded file. Sentiment percentages reflect Logistic Regression predictions and do not represent star ratings or model test-set accuracy.</i>",
            sub_style,
        )
    )

    elements.append(Paragraph("Product Intelligence Summary", sec_style))
    prod_rows = [["Product Name", "Price / Currency", "Customer Rating", "Reviews (+ / -)", "Avg Conf."]]
    for p in analysis["products"][:40]:
        prod_rows.append(
            [
                Paragraph(str(p["product_name"]).replace("&", "&amp;").replace("<", "&lt;"), cell_style),
                Paragraph(f"{p['price']} ({p['currency']})".replace("&", "&amp;"), cell_style),
                Paragraph(str(p["customer_rating"]).replace("&", "&amp;"), cell_style),
                f"{p['valid_reviews']} ({p['positive_reviews']}+ / {p['negative_reviews']}-)",
                f"{p['average_confidence']}%",
            ]
        )
    prod_table = Table(
        prod_rows,
        colWidths=[2.1 * inch, 1.45 * inch, 1.35 * inch, 1.15 * inch, 0.75 * inch],
        repeatRows=1,
    )
    prod_table.setStyle(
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
    elements.append(prod_table)

    doc.build(elements)
    buf.seek(0)
    return buf.getvalue()
