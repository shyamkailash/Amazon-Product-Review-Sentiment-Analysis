from collections import defaultdict
from typing import Any, Dict, List

import numpy as np

from backend.agents.feedback_analysis_agent import analyze_feedback_themes
from backend.agents.price_extraction_agent import NOT_AVAILABLE
from backend.bulk_analysis import BATCH_SIZE


def predict_review_sentiments(
    reviews: List[Dict[str, Any]],
    model: Any,
    tfidf: Any,
) -> List[Dict[str, Any]]:
    """
    Run existing TF-IDF + Logistic Regression model on valid extracted reviews.
    Produces predictions identical to /predict for the same review text.
    """
    valid_indices: List[int] = []
    cleaned_texts: List[str] = []

    for idx, rev in enumerate(reviews):
        if rev.get("record_status") == "Valid" and rev.get("cleaned_review"):
            rev["status"] = "Pending"
            valid_indices.append(idx)
            cleaned_texts.append(rev["cleaned_review"])
        else:
            rev["predicted_sentiment"] = None
            rev["sentiment_label"] = None
            rev["confidence"] = None
            rev["status"] = rev.get("record_status") or "Skipped"

    for start in range(0, len(valid_indices), BATCH_SIZE):
        batch_idx = valid_indices[start : start + BATCH_SIZE]
        batch_txt = cleaned_texts[start : start + BATCH_SIZE]

        try:
            vectors = tfidf.transform(batch_txt)
            preds = model.predict(vectors)
            probs = model.predict_proba(vectors)
            for offset, pos in enumerate(batch_idx):
                label = int(preds[offset])
                conf = round(float(np.max(probs[offset]) * 100), 2)
                reviews[pos]["predicted_sentiment"] = "Positive" if label == 1 else "Negative"
                reviews[pos]["sentiment_label"] = label
                reviews[pos]["confidence"] = conf
                reviews[pos]["status"] = "Analyzed"
        except Exception:
            for offset, pos in enumerate(batch_idx):
                try:
                    vec = tfidf.transform([batch_txt[offset]])
                    label = int(model.predict(vec)[0])
                    prob = model.predict_proba(vec)[0]
                    conf = round(float(np.max(prob) * 100), 2)
                    reviews[pos]["predicted_sentiment"] = "Positive" if label == 1 else "Negative"
                    reviews[pos]["sentiment_label"] = label
                    reviews[pos]["confidence"] = conf
                    reviews[pos]["status"] = "Analyzed"
                except Exception as rec_err:
                    reviews[pos]["predicted_sentiment"] = None
                    reviews[pos]["sentiment_label"] = None
                    reviews[pos]["confidence"] = None
                    reviews[pos]["status"] = f"Failed ({str(rec_err)[:60]})"

    return reviews


def aggregate_product_intelligence(
    products_meta: Dict[str, Dict[str, Any]],
    reviews: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Group predicted reviews by product and compute product-level statistics,
    rating distributions, feedback themes, and overall dashboard summary.
    """
    grouped_reviews: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for rev in reviews:
        grouped_reviews[rev["product_name"]].append(rev)

    product_reports: List[Dict[str, Any]] = []
    for prod_name, meta in products_meta.items():
        prod_revs = grouped_reviews.get(prod_name, [])
        analyzed = [r for r in prod_revs if r.get("status") == "Analyzed"]
        analyzed_count = len(analyzed)
        pos_count = sum(1 for r in analyzed if r.get("sentiment_label") == 1)
        neg_count = sum(1 for r in analyzed if r.get("sentiment_label") == 0)
        skipped_count = len(prod_revs) - analyzed_count

        pos_pct = round((pos_count / analyzed_count) * 100, 2) if analyzed_count > 0 else 0.0
        neg_pct = round((neg_count / analyzed_count) * 100, 2) if analyzed_count > 0 else 0.0
        avg_conf = (
            round(sum(r["confidence"] for r in analyzed if r.get("confidence") is not None) / analyzed_count, 2)
            if analyzed_count > 0
            else 0.0
        )

        # Actual customer rating aggregation (strictly from uploaded file, never from sentiment)
        numeric_ratings = [
            r["rating_numeric"]
            for r in prod_revs
            if r.get("rating_numeric") is not None
        ]
        rating_dist: Dict[str, int] = defaultdict(int)
        for val in numeric_ratings:
            bucket = f"{int(round(val))}★"
            rating_dist[bucket] += 1

        if numeric_ratings:
            avg_rating = round(sum(numeric_ratings) / len(numeric_ratings), 2)
            rating_display = f"{avg_rating}/5 ({len(numeric_ratings)} review rating(s))"
            rating_status = "Extracted successfully"
        elif meta.get("rating") and meta["rating"] != NOT_AVAILABLE:
            rating_display = meta["rating"]
            rating_status = meta.get("rating_status", "Extracted successfully")
        else:
            rating_display = NOT_AVAILABLE
            rating_status = "Not available"

        themes = analyze_feedback_themes(prod_revs)

        product_reports.append(
            {
                "product_name": prod_name,
                "product_id": meta.get("product_id", NOT_AVAILABLE),
                "description": meta.get("description", NOT_AVAILABLE),
                "product_extraction_status": meta.get("extraction_status", "Not available"),
                "price": meta.get("price", NOT_AVAILABLE),
                "currency": meta.get("currency", NOT_AVAILABLE),
                "original_price": meta.get("original_price", NOT_AVAILABLE),
                "discounted_price": meta.get("discounted_price", NOT_AVAILABLE),
                "discount_percentage": meta.get("discount_percentage", NOT_AVAILABLE),
                "price_candidates": meta.get("price_candidates", []),
                "price_extraction_status": meta.get("price_extraction_status", "Not available"),
                "customer_rating": rating_display,
                "rating_extraction_status": rating_status,
                "rating_distribution": [
                    {"rating": k, "count": v} for k, v in sorted(rating_dist.items())
                ],
                "total_reviews": len(prod_revs),
                "valid_reviews": analyzed_count,
                "skipped_or_missing": skipped_count,
                "positive_reviews": pos_count,
                "negative_reviews": neg_count,
                "positive_percentage": pos_pct,
                "negative_percentage": neg_pct,
                "average_confidence": avg_conf,
                "feedback_themes": themes,
                "sources": meta.get("sources", []),
            }
        )

    total_extracted = len(reviews)
    total_valid = sum(p["valid_reviews"] for p in product_reports)
    total_pos = sum(p["positive_reviews"] for p in product_reports)
    total_neg = sum(p["negative_reviews"] for p in product_reports)
    products_with_prices = sum(
        1 for p in product_reports if p["price"] != NOT_AVAILABLE
    )
    products_with_ratings = sum(
        1 for p in product_reports if p["customer_rating"] != NOT_AVAILABLE
    )

    dashboard = {
        "identified_products": len(product_reports),
        "total_extracted_reviews": total_extracted,
        "valid_reviews": total_valid,
        "total_positive": total_pos,
        "total_negative": total_neg,
        "products_with_prices": products_with_prices,
        "products_with_ratings": products_with_ratings,
    }

    return {
        "dashboard": dashboard,
        "products": product_reports,
    }
