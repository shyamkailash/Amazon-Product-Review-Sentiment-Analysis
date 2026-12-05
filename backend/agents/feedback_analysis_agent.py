import re
from typing import Any, Dict, List

THEME_PATTERNS: Dict[str, List[str]] = {
    "Product Quality": [r"\bquality\b", r"\bbuild\b", r"\bmaterial\b", r"\bfinish\b", r"\bcraftsmanship\b"],
    "Delivery Experience": [r"\bdelivery\b", r"\bshipping\b", r"\bshipped\b", r"\barrived\b", r"\blate\b", r"\bfast\b"],
    "Packaging": [r"\bpackaging\b", r"\bpackage\b", r"\bbox\b", r"\bsealed\b", r"\bdamaged box\b"],
    "Battery Performance": [r"\bbattery\b", r"\bcharge\b", r"\bcharging\b", r"\bbackup\b", r"\bdrain\b"],
    "Durability": [r"\bdurable\b", r"\bdurability\b", r"\bsturdy\b", r"\bbroke\b", r"\bbroken\b", r"\blasts?\b", r"\bwaste\b"],
    "Value for Money": [r"\bvalue\b", r"\bworth\b", r"\bprice\b", r"\bexpensive\b", r"\bcheap\b", r"\bbudget\b", r"\bmoney\b"],
    "Customer Satisfaction": [r"\blove\b", r"\bamazing\b", r"\bawesome\b", r"\bhappy\b", r"\bsatisfied\b", r"\bdisappointed\b", r"\brecommend\b"],
    "Audio / Display": [r"\bsound\b", r"\baudio\b", r"\bmic\b", r"\bmicrophone\b", r"\bscreen\b", r"\bdisplay\b", r"\bclarity\b"],
}


def analyze_feedback_themes(reviews: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Identify recurring feedback themes strictly from actual extracted reviews.
    Only returns themes supported by at least one review.
    """
    valid_reviews = [r for r in reviews if r.get("status") == "Analyzed" and r.get("original_review")]
    if not valid_reviews:
        return []

    themes_out: List[Dict[str, Any]] = []
    for theme_name, patterns in THEME_PATTERNS.items():
        combined_re = re.compile("|".join(patterns), re.IGNORECASE)
        matched = [r for r in valid_reviews if combined_re.search(r["original_review"])]
        if not matched:
            continue

        pos = sum(1 for r in matched if r.get("sentiment_label") == 1)
        neg = sum(1 for r in matched if r.get("sentiment_label") == 0)
        excerpts = [
            {
                "review": r["original_review"][:140] + ("..." if len(r["original_review"]) > 140 else ""),
                "sentiment": r.get("predicted_sentiment"),
                "source": r.get("source"),
            }
            for r in matched[:3]
        ]

        themes_out.append(
            {
                "theme": theme_name,
                "mention_count": len(matched),
                "positive_mentions": pos,
                "negative_mentions": neg,
                "supporting_excerpts": excerpts,
            }
        )

    themes_out.sort(key=lambda t: t["mention_count"], reverse=True)
    return themes_out
