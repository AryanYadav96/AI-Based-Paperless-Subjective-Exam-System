from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    CheatingLog,
    Course,
    EvaluationResult,
    ExamSession,
    Examination,
    Question,
    StudentResponse,
    User,
    UserRole,
)
from app.schemas import (
    CheatingLogOut,
    EvaluationDetailOut,
    ExamCreate,
    ExamOut,
    QuestionCreate,
    QuestionTeacherOut,
    SessionReviewOut,
    TeacherOverrideRequest,
    UserOut,
)
from app.security import require_roles, sanitize_text
from app.services.grading_service import apply_teacher_override, evaluate_session_with_db

router = APIRouter(prefix="/api/teacher", tags=["Teacher & Grading"])
teacher_or_admin = require_roles(UserRole.teacher, UserRole.admin)


def _exam_to_out(exam: Examination) -> ExamOut:
    total_marks = sum(q.max_marks for q in exam.questions)
    return ExamOut(
        exam_id=exam.exam_id,
        course_id=exam.course_id,
        title=exam.title,
        description=exam.description,
        created_by=exam.created_by,
        duration_minutes=exam.duration_minutes,
        schedule_start=exam.schedule_start,
        schedule_end=exam.schedule_end,
        autosave_interval_sec=exam.autosave_interval_sec,
        shuffle_questions=exam.shuffle_questions,
        is_published=exam.is_published,
        results_published=exam.results_published,
        created_at=exam.created_at,
        total_marks=round(total_marks, 2),
        question_count=len(exam.questions),
    )


def _verify_exam_owner(exam: Examination | None, user: User) -> Examination:
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Examination not found.")
    if user.role != UserRole.admin and exam.created_by != user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not own this examination.")
    return exam


@router.post("/exams", response_model=ExamOut, status_code=status.HTTP_201_CREATED)
def create_exam(
    payload: ExamCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> ExamOut:
    if payload.course_id is not None:
        course = db.query(Course).filter(Course.course_id == payload.course_id).first()
        if course is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found.")

    exam = Examination(
        title=sanitize_text(payload.title),
        description=sanitize_text(payload.description) if payload.description else None,
        course_id=payload.course_id,
        created_by=current_user.user_id,
        duration_minutes=payload.duration_minutes,
        schedule_start=payload.schedule_start,
        schedule_end=payload.schedule_end,
        autosave_interval_sec=payload.autosave_interval_sec,
        shuffle_questions=payload.shuffle_questions,
        is_published=payload.is_published,
    )
    db.add(exam)
    db.commit()
    db.refresh(exam)
    return _exam_to_out(exam)


@router.get("/exams", response_model=list[ExamOut])
def list_teacher_exams(
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> list[ExamOut]:
    query = db.query(Examination).options(joinedload(Examination.questions))
    if current_user.role != UserRole.admin:
        query = query.filter(Examination.created_by == current_user.user_id)
    exams = query.order_by(Examination.created_at.desc()).all()
    return [_exam_to_out(e) for e in exams]


@router.post("/exams/{exam_id}/publish", response_model=ExamOut)
def publish_exam(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> ExamOut:
    exam = db.query(Examination).options(joinedload(Examination.questions)).filter(Examination.exam_id == exam_id).first()
    exam = _verify_exam_owner(exam, current_user)
    if not exam.questions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot publish an examination with zero questions.",
        )
    exam.is_published = True
    db.commit()
    db.refresh(exam)
    return _exam_to_out(exam)


@router.post("/exams/{exam_id}/questions", response_model=QuestionTeacherOut, status_code=status.HTTP_201_CREATED)
def add_question(
    exam_id: int,
    payload: QuestionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> Question:
    exam = db.query(Examination).filter(Examination.exam_id == exam_id).first()
    exam = _verify_exam_owner(exam, current_user)

    cleaned_keywords = [sanitize_text(k) for k in payload.keywords if sanitize_text(k)]
    question = Question(
        exam_id=exam.exam_id,
        question_text=sanitize_text(payload.question_text),
        max_marks=payload.max_marks,
        model_answer=sanitize_text(payload.model_answer),
        keywords=cleaned_keywords,
        semantic_weight=payload.semantic_weight,
        keyword_weight=payload.keyword_weight,
        order_index=payload.order_index,
    )
    db.add(question)
    db.commit()
    db.refresh(question)
    return question


@router.get("/exams/{exam_id}/questions", response_model=list[QuestionTeacherOut])
def list_exam_questions(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> list[Question]:
    exam = db.query(Examination).filter(Examination.exam_id == exam_id).first()
    exam = _verify_exam_owner(exam, current_user)
    return (
        db.query(Question)
        .filter(Question.exam_id == exam.exam_id)
        .order_by(Question.order_index.asc(), Question.question_id.asc())
        .all()
    )


@router.get("/students/search", response_model=list[UserOut])
def search_students(
    q: str = Query(default="", description="Search by student full name, username, or roll number"),
    db: Session = Depends(get_db),
    _teacher: User = Depends(teacher_or_admin),
) -> list[User]:
    """Allows teachers to search and view student records by name (Presentation Slide 9)."""
    query = db.query(User).filter(User.role == UserRole.student)
    term = q.strip()
    if term:
        pattern = f"%{term}%"
        query = query.filter(
            or_(
                User.full_name.ilike(pattern),
                User.username.ilike(pattern),
                User.roll_number.ilike(pattern),
            )
        )
    return query.order_by(User.full_name.asc()).all()


@router.get("/exams/{exam_id}/submissions")
def list_exam_submissions(
    exam_id: int,
    student_name: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> list[dict]:
    exam = db.query(Examination).options(joinedload(Examination.questions)).filter(Examination.exam_id == exam_id).first()
    exam = _verify_exam_owner(exam, current_user)
    total_max = round(sum(q.max_marks for q in exam.questions), 2)

    query = (
        db.query(ExamSession)
        .options(joinedload(ExamSession.student), joinedload(ExamSession.cheating_logs))
        .filter(ExamSession.exam_id == exam_id)
    )
    if student_name:
        query = query.join(ExamSession.student).filter(User.full_name.ilike(f"%{student_name.strip()}%"))

    sessions = query.order_by(ExamSession.started_at.desc()).all()
    return [
        {
            "session_id": s.session_id,
            "student_id": s.student_id,
            "student_name": s.student.full_name,
            "roll_number": s.student.roll_number,
            "status": s.status.value,
            "stop_reason": s.stop_reason,
            "started_at": s.started_at,
            "submitted_at": s.submitted_at,
            "total_max_marks": total_max,
            "total_ai_score": s.total_ai_score,
            "total_final_score": s.total_final_score,
            "is_graded": s.is_graded,
            "cheating_events_count": len(s.cheating_logs),
        }
        for s in sessions
    ]


@router.get("/sessions/{session_id}/review", response_model=SessionReviewOut)
def get_session_review(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> SessionReviewOut:
    """Split-screen review payload with NLP highlights, model answers, AI & manual scores (SRS FR-8)."""
    session = (
        db.query(ExamSession)
        .options(
            joinedload(ExamSession.student),
            joinedload(ExamSession.examination).joinedload(Examination.questions),
            joinedload(ExamSession.responses).joinedload(StudentResponse.evaluation),
            joinedload(ExamSession.cheating_logs),
        )
        .filter(ExamSession.session_id == session_id)
        .first()
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    _verify_exam_owner(session.examination, current_user)

    questions_by_id = {q.question_id: q for q in session.examination.questions}
    total_max = round(sum(q.max_marks for q in session.examination.questions), 2)

    eval_items: list[EvaluationDetailOut] = []
    for resp in session.responses:
        q = questions_by_id.get(resp.question_id)
        if q is None or resp.evaluation is None:
            continue
        ev = resp.evaluation
        eval_items.append(
            EvaluationDetailOut(
                eval_id=ev.eval_id,
                response_id=resp.response_id,
                question_id=q.question_id,
                question_text=q.question_text,
                max_marks=q.max_marks,
                model_answer=q.model_answer,
                rubric_keywords=q.keywords or [],
                student_answer=resp.answer_text,
                semantic_score=ev.semantic_score,
                keyword_score=ev.keyword_score,
                matched_keywords=ev.matched_keywords or [],
                missing_keywords=ev.missing_keywords or [],
                highlighted_spans=ev.highlighted_spans or [],
                ai_suggested_score=ev.ai_suggested_score,
                final_score=ev.final_score,
                teacher_override=ev.teacher_override,
                teacher_feedback=ev.teacher_feedback,
                reviewed_at=ev.reviewed_at,
            )
        )

    return SessionReviewOut(
        session_id=session.session_id,
        exam_id=session.exam_id,
        exam_title=session.examination.title,
        student_id=session.student_id,
        student_name=session.student.full_name,
        roll_number=session.student.roll_number,
        status=session.status,
        stop_reason=session.stop_reason,
        started_at=session.started_at,
        submitted_at=session.submitted_at,
        total_max_marks=total_max,
        total_ai_score=session.total_ai_score,
        total_final_score=session.total_final_score,
        is_graded=session.is_graded,
        cheating_events_count=len(session.cheating_logs),
        evaluations=eval_items,
    )


@router.post("/sessions/{session_id}/evaluate-now")
async def trigger_manual_evaluation(
    session_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> dict:
    session = db.query(ExamSession).options(joinedload(ExamSession.examination)).filter(ExamSession.session_id == session_id).first()
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    _verify_exam_owner(session.examination, current_user)

    updated = await evaluate_session_with_db(db, session_id)
    return {
        "session_id": updated.session_id,
        "is_graded": updated.is_graded,
        "total_ai_score": updated.total_ai_score,
        "total_final_score": updated.total_final_score,
    }


@router.put("/evaluations/{eval_id}/override")
def override_evaluation_score(
    eval_id: int,
    payload: TeacherOverrideRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> dict:
    evaluation = db.query(EvaluationResult).filter(EvaluationResult.eval_id == eval_id).first()
    if evaluation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation record not found.")

    response = db.query(StudentResponse).filter(StudentResponse.response_id == evaluation.response_id).first()
    session = db.query(ExamSession).options(joinedload(ExamSession.examination)).filter(ExamSession.session_id == response.session_id).first()
    _verify_exam_owner(session.examination, current_user)

    updated = apply_teacher_override(
        db=db,
        evaluation=evaluation,
        teacher_id=current_user.user_id,
        new_score=payload.final_score,
        feedback=sanitize_text(payload.teacher_feedback) if payload.teacher_feedback else None,
        reason=sanitize_text(payload.reason) if payload.reason else None,
    )
    db.refresh(session)
    return {
        "eval_id": updated.eval_id,
        "ai_suggested_score": updated.ai_suggested_score,
        "final_score": updated.final_score,
        "teacher_override": updated.teacher_override,
        "teacher_feedback": updated.teacher_feedback,
        "session_total_final_score": session.total_final_score,
    }


@router.post("/exams/{exam_id}/publish-results", response_model=ExamOut)
def publish_exam_results(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> ExamOut:
    exam = db.query(Examination).options(joinedload(Examination.questions)).filter(Examination.exam_id == exam_id).first()
    exam = _verify_exam_owner(exam, current_user)
    exam.results_published = True
    db.commit()
    db.refresh(exam)
    return _exam_to_out(exam)


@router.get("/exams/{exam_id}/cheating-logs", response_model=list[CheatingLogOut])
def get_exam_cheating_logs(
    exam_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(teacher_or_admin),
) -> list[CheatingLogOut]:
    exam = db.query(Examination).filter(Examination.exam_id == exam_id).first()
    exam = _verify_exam_owner(exam, current_user)
    logs = (
        db.query(CheatingLog)
        .filter(CheatingLog.exam_id == exam_id)
        .order_by(CheatingLog.detected_at.desc())
        .all()
    )
    out: list[CheatingLogOut] = []
    for log in logs:
        student = db.query(User).filter(User.user_id == log.student_id).first()
        out.append(
            CheatingLogOut(
                log_id=log.log_id,
                session_id=log.session_id,
                exam_id=log.exam_id,
                exam_title=exam.title,
                student_id=log.student_id,
                student_name=student.full_name if student else "",
                roll_number=student.roll_number if student else None,
                event_type=log.event_type,
                details=log.details,
                auto_stopped=log.auto_stopped,
                detected_at=log.detected_at,
            )
        )
    return out
