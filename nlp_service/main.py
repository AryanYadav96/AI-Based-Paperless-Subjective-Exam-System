from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

from nlp_service.engine import NLPEvaluationEngine

app = FastAPI(
    title="AI Paperless Exam - NLP Evaluation Microservice",
    description="Decoupled RESTful NLP service for semantic similarity and keyword matching.",
    version="1.0.0",
)

_engine = NLPEvaluationEngine()


class EvaluateRequest(BaseModel):
    response_id: int | None = None
    student_answer: str = ""
    model_answer: str
    keywords: list[str] = Field(default_factory=list)
    max_marks: float = Field(gt=0)
    semantic_weight: float = Field(default=0.7, ge=0, le=1)
    keyword_weight: float = Field(default=0.3, ge=0, le=1)


class EvaluateResponse(BaseModel):
    response_id: int | None = None
    semantic_score: float
    keyword_score: float
    matched_keywords: list[str]
    missing_keywords: list[str]
    highlighted_spans: list[dict[str, Any]]
    ai_suggested_score: float
    engine_used: str


class BatchEvaluateRequest(BaseModel):
    items: list[EvaluateRequest]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "engine": _engine.active_mode}


@app.post("/evaluate", response_model=EvaluateResponse)
def evaluate_single(payload: EvaluateRequest) -> EvaluateResponse:
    result = _engine.evaluate(
        student_answer=payload.student_answer,
        model_answer=payload.model_answer,
        keywords=payload.keywords,
        max_marks=payload.max_marks,
        semantic_weight=payload.semantic_weight,
        keyword_weight=payload.keyword_weight,
    )
    return EvaluateResponse(
        response_id=payload.response_id,
        semantic_score=result.semantic_score,
        keyword_score=result.keyword_score,
        matched_keywords=result.matched_keywords,
        missing_keywords=result.missing_keywords,
        highlighted_spans=result.highlighted_spans,
        ai_suggested_score=result.ai_suggested_score,
        engine_used=result.engine_used,
    )


@app.post("/evaluate/batch", response_model=list[EvaluateResponse])
def evaluate_batch(payload: BatchEvaluateRequest) -> list[EvaluateResponse]:
    return [evaluate_single(item) for item in payload.items]
