from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app import database
from app.models import (
    EvaluationResult,
    Examination,
    ExamSession,
    OverrideAuditLog,
    Question,
    StudentResponse,
)
from app.services.evaluation_client import evaluate_batch_via_nlp


def recalculate_session_totals(db: Session, session: ExamSession) -> None:
    responses = (
        db.query(StudentResponse)
        .options(joinedload(StudentResponse.evaluation))
        .filter(StudentResponse.session_id == session.session_id)
        .all()
    )
    total_ai = 0.0
    total_final = 0.0
    for resp in responses:
        if resp.evaluation is not None:
            total_ai += resp.evaluation.ai_suggested_score
            total_final += resp.evaluation.final_score
    session.total_ai_score = round(total_ai, 2)
    session.total_final_score = round(total_final, 2)


async def evaluate_session_async(session_id: int) -> None:
    """Background-safe async evaluation task using its own DB session."""
    db = database.SessionLocal()
    try:
        await evaluate_session_with_db(db, session_id)
    finally:
        db.close()


async def evaluate_session_with_db(db: Session, session_id: int) -> ExamSession:
    session = (
        db.query(ExamSession)
        .options(
            joinedload(ExamSession.examination).joinedload(Examination.questions)
        )
        .filter(ExamSession.session_id == session_id)
        .first()
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")

    questions: list[Question] = session.examination.questions
    existing_responses = {
        r.question_id: r
        for r in db.query(StudentResponse).filter(StudentResponse.session_id == session_id).all()
    }

    now = datetime.now(timezone.utc)
    payload_items: list[dict] = []
    response_by_id: dict[int, StudentResponse] = {}

    for q in questions:
        resp = existing_responses.get(q.question_id)
        if resp is None:
            resp = StudentResponse(
                session_id=session.session_id,
                question_id=q.question_id,
                student_id=session.student_id,
                answer_text="",
                word_count=0,
                submitted_at=now,
                is_final=True,
            )
            db.add(resp)
            db.flush()
        else:
            resp.is_final = True
            if resp.submitted_at is None:
                resp.submitted_at = now

        response_by_id[resp.response_id] = resp
        payload_items.append(
            {
                "response_id": resp.response_id,
                "student_answer": resp.answer_text,
                "model_answer": q.model_answer,
                "keywords": q.keywords or [],
                "max_marks": q.max_marks,
                "semantic_weight": q.semantic_weight,
                "keyword_weight": q.keyword_weight,
            }
        )

    nlp_results = await evaluate_batch_via_nlp(payload_items)

    for item in nlp_results:
        resp_id = int(item["response_id"])
        existing_eval = (
            db.query(EvaluationResult).filter(EvaluationResult.response_id == resp_id).first()
        )
        if existing_eval is None:
            eval_row = EvaluationResult(
                response_id=resp_id,
                semantic_score=item["semantic_score"],
                keyword_score=item["keyword_score"],
                matched_keywords=item["matched_keywords"],
                missing_keywords=item["missing_keywords"],
                highlighted_spans=item["highlighted_spans"],
                ai_suggested_score=item["ai_suggested_score"],
                final_score=item["ai_suggested_score"],
                teacher_override=False,
                evaluated_at=now,
            )
            db.add(eval_row)
        else:
            existing_eval.semantic_score = item["semantic_score"]
            existing_eval.keyword_score = item["keyword_score"]
            existing_eval.matched_keywords = item["matched_keywords"]
            existing_eval.missing_keywords = item["missing_keywords"]
            existing_eval.highlighted_spans = item["highlighted_spans"]
            existing_eval.ai_suggested_score = item["ai_suggested_score"]
            if not existing_eval.teacher_override:
                existing_eval.final_score = item["ai_suggested_score"]
            existing_eval.evaluated_at = now

    db.flush()
    recalculate_session_totals(db, session)
    session.is_graded = True
    db.commit()
    db.refresh(session)
    return session


def apply_teacher_override(
    db: Session,
    evaluation: EvaluationResult,
    teacher_id: int,
    new_score: float,
    feedback: str | None,
    reason: str | None,
) -> EvaluationResult:
    response = db.query(StudentResponse).filter(StudentResponse.response_id == evaluation.response_id).first()
    if response is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student response not found.")

    question = db.query(Question).filter(Question.question_id == response.question_id).first()
    if question is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")

    if new_score < 0 or new_score > question.max_marks:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"final_score must be between 0 and {question.max_marks}.",
        )

    previous_score = evaluation.final_score
    now = datetime.now(timezone.utc)

    audit = OverrideAuditLog(
        eval_id=evaluation.eval_id,
        teacher_id=teacher_id,
        previous_score=previous_score,
        new_score=round(new_score, 2),
        reason=reason,
        created_at=now,
    )
    db.add(audit)

    evaluation.final_score = round(new_score, 2)
    evaluation.teacher_override = True
    if feedback is not None:
        evaluation.teacher_feedback = feedback
    evaluation.reviewed_by = teacher_id
    evaluation.reviewed_at = now

    session = db.query(ExamSession).filter(ExamSession.session_id == response.session_id).first()
    if session is not None:
        db.flush()
        recalculate_session_totals(db, session)

    db.commit()
    db.refresh(evaluation)
    return evaluation
