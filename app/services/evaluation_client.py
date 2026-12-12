from __future__ import annotations

from typing import Any

import httpx

from app.config import settings
from nlp_service.engine import NLPEvaluationEngine

_local_engine: NLPEvaluationEngine | None = None


def _get_local_engine() -> NLPEvaluationEngine:
    global _local_engine
    if _local_engine is None:
        _local_engine = NLPEvaluationEngine(mode=settings.NLP_ENGINE_MODE)
    return _local_engine


async def evaluate_batch_via_nlp(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Calls the decoupled NLP Evaluation Microservice over REST JSON when
    NLP_USE_HTTP_MICROSERVICE=true, or runs the identical NLP engine locally.
    """
    if not items:
        return []

    if settings.NLP_USE_HTTP_MICROSERVICE:
        url = f"{settings.NLP_SERVICE_URL.rstrip('/')}/evaluate/batch"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, json={"items": items})
            resp.raise_for_status()
            return resp.json()

    engine = _get_local_engine()
    results: list[dict[str, Any]] = []
    for item in items:
        out = engine.evaluate(
            student_answer=item.get("student_answer", ""),
            model_answer=item["model_answer"],
            keywords=item.get("keywords", []),
            max_marks=float(item["max_marks"]),
            semantic_weight=float(item.get("semantic_weight", 0.7)),
            keyword_weight=float(item.get("keyword_weight", 0.3)),
        )
        results.append(
            {
                "response_id": item.get("response_id"),
                "semantic_score": out.semantic_score,
                "keyword_score": out.keyword_score,
                "matched_keywords": out.matched_keywords,
                "missing_keywords": out.missing_keywords,
                "highlighted_spans": out.highlighted_spans,
                "ai_suggested_score": out.ai_suggested_score,
                "engine_used": out.engine_used,
            }
        )
    return results
