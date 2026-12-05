
from pathlib import Path

import joblib
import numpy as np

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.preprocessing import clean_text
from backend.bulk_routes import create_bulk_router
from backend.agent_routes import create_agent_router


# --------------------------------------------------
# 1. PROJECT PATHS
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
MODEL_DIR = BASE_DIR / "model"

MODEL_PATH = MODEL_DIR / "sentiment_model.pkl"
VECTORIZER_PATH = MODEL_DIR / "tfidf_vectorizer.pkl"


# --------------------------------------------------
# 2. LOAD TRAINED MODEL
# --------------------------------------------------

if not MODEL_PATH.exists() or not VECTORIZER_PATH.exists():
    raise FileNotFoundError(
        "Trained model or TF-IDF vectorizer not found."
    )

model = joblib.load(MODEL_PATH)
tfidf = joblib.load(VECTORIZER_PATH)


# --------------------------------------------------
# 3. INITIALIZE FASTAPI
# --------------------------------------------------

app = FastAPI(
    title="Amazon Product Review Sentiment API",
    description="Sentiment analysis using TF-IDF and Logistic Regression.",
    version="1.0.0"
)


# --------------------------------------------------
# 4. CORS CONFIGURATION
# --------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------
# 5. REQUEST VALIDATION
# --------------------------------------------------

class ReviewRequest(BaseModel):
    review: str = Field(
        ...,
        min_length=3,
        max_length=5000,
        description="Customer product review"
    )


# --------------------------------------------------
# 6. ROOT ENDPOINT
# --------------------------------------------------

@app.get("/")
def home():
    return {
        "message": "Amazon Sentiment Analysis API",
        "status": "Running",
        "version": "1.0.0"
    }


# --------------------------------------------------
# 7. HEALTH CHECK
# --------------------------------------------------

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "model_loaded": model is not None,
        "vectorizer_loaded": tfidf is not None
    }


# --------------------------------------------------
# 8. MODEL INFORMATION
# --------------------------------------------------

@app.get("/model-info")
def model_info():
    return {
        "algorithm": "Logistic Regression",
        "vectorization": "TF-IDF",
        "features": len(tfidf.get_feature_names_out()),
        "classes": [int(c) for c in model.classes_]
    }


# --------------------------------------------------
# 9. SENTIMENT PREDICTION
# --------------------------------------------------

@app.post("/predict")
def predict_sentiment(request: ReviewRequest):

    try:
        cleaned_review = clean_text(request.review)

        if not cleaned_review:
            raise HTTPException(
                status_code=400,
                detail="Review contains no usable text."
            )

        review_vector = tfidf.transform([cleaned_review])

        prediction = int(model.predict(review_vector)[0])

        probabilities = model.predict_proba(review_vector)[0]

        sentiment = (
            "Positive" if prediction == 1 else "Negative"
        )

        confidence = float(np.max(probabilities) * 100)

        return {
            "original_review": request.review,
            "cleaned_review": cleaned_review,
            "sentiment": sentiment,
            "sentiment_label": prediction,
            "confidence": round(confidence, 2)
        }

    except HTTPException:
        raise

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Prediction failed: {str(error)}"
        )


# --------------------------------------------------
# 10. MODEL PERFORMANCE
# --------------------------------------------------

@app.get("/model-performance")
def model_performance():
    return {
        "accuracy": 87.65,
        "precision": 88.08,
        "recall": 88.34,
        "f1_score": 88.21,
        "test_samples": 2000
    }


# --------------------------------------------------
# 11. BULK REVIEW ANALYSIS ROUTER
# --------------------------------------------------

app.include_router(create_bulk_router(model, tfidf))
app.include_router(create_agent_router(model, tfidf))
