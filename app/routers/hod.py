from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    CheatingLog,
    EvaluationResult,
    ExamSession,
    Examination,
    SessionStatus,
    StudentResponse,
    User,
    UserRole,
)
from app.schemas import CheatingLogOut
from app.security import require_roles

router = APIRouter(prefix="/api/hod", tags=["HOD Read-Only Dashboard"])
hod_only = require_roles(UserRole.hod, UserRole.admin)


@router.get("/overview")
def get_hod_overview(
    db: Session = Depends(get_db),
    _hod: User = Depends(hod_only),
) -> dict:
    """Read-only institutional analytics overview for HOD."""
    total_students = db.query(User).filter(User.role == UserRole.student).count()
    total_teachers = db.query(User).filter(User.role == UserRole.teacher).count()
    total_exams = db.query(Examination).count()
    sessions = db.query(ExamSession).options(joinedload(ExamSession.examination)).all()

    auto_stopped_count = sum(1 for s in sessions if s.status == SessionStatus.auto_stopped_cheating)
    submitted_count = sum(1 for s in sessions if s.status in (SessionStatus.submitted, SessionStatus.timed_out))
    graded_sessions = [s for s in sessions if s.is_graded]
    avg_score = (
        round(sum(s.total_final_score for s in graded_sessions) / len(graded_sessions), 2)
        if graded_sessions
        else 0.0
    )

    # Aggregate missing keywords to highlight common student misconceptions (SRS 8.2 Analytics)
    evals = db.query(EvaluationResult).all()
    missing_counter: dict[str, int] = {}
    for ev in evals:
        for kw in ev.missing_keywords or []:
            missing_counter[kw] = missing_counter.get(kw, 0) + 1
    top_missing = sorted(missing_counter.items(), key=lambda x: x[1], reverse=True)[:10]

    return {
        "total_students": total_students,
        "total_teachers": total_teachers,
        "total_exams": total_exams,
        "total_sessions": len(sessions),
        "submitted_sessions": submitted_count,
        "auto_stopped_cheating_sessions": auto_stopped_count,
        "total_cheating_events": db.query(CheatingLog).count(),
        "average_final_score": avg_score,
        "common_missed_concepts": [{"keyword": k, "miss_count": v} for k, v in top_missing],
    }


@router.get("/results")
def get_hod_results(
    exam_id: int | None = None,
    student_name: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _hod: User = Depends(hod_only),
) -> list[dict]:
    """Read-only student performance view across exams (Slide 6 & 10)."""
    query = (
        db.query(ExamSession)
        .options(
            joinedload(ExamSession.student),
            joinedload(ExamSession.examination).joinedload(Examination.questions),
            joinedload(ExamSession.cheating_logs),
        )
    )
    if exam_id is not None:
        query = query.filter(ExamSession.exam_id == exam_id)
    if student_name:
        query = query.join(ExamSession.student).filter(User.full_name.ilike(f"%{student_name.strip()}%"))

    sessions = query.order_by(ExamSession.started_at.desc()).all()
    output: list[dict] = []
    for s in sessions:
        max_marks = round(sum(q.max_marks for q in s.examination.questions), 2)
        pct = round((s.total_final_score / max_marks) * 100, 2) if max_marks > 0 else 0.0
        output.append(
            {
                "session_id": s.session_id,
                "exam_id": s.exam_id,
                "exam_title": s.examination.title,
                "student_id": s.student_id,
                "student_name": s.student.full_name,
                "roll_number": s.student.roll_number,
                "status": s.status.value,
                "stop_reason": s.stop_reason,
                "total_max_marks": max_marks,
                "total_ai_score": s.total_ai_score,
                "total_final_score": s.total_final_score,
                "percentage": pct,
                "is_graded": s.is_graded,
                "cheating_events_count": len(s.cheating_logs),
                "submitted_at": s.submitted_at,
            }
        )
    return output


@router.get("/cheating-logs", response_model=list[CheatingLogOut])
def get_hod_cheating_logs(
    exam_id: int | None = None,
    db: Session = Depends(get_db),
    _hod: User = Depends(hod_only),
) -> list[CheatingLogOut]:
    """Read-only view of flagged cheating cases for HOD oversight."""
    query = db.query(CheatingLog)
    if exam_id is not None:
        query = query.filter(CheatingLog.exam_id == exam_id)
    logs = query.order_by(CheatingLog.detected_at.desc()).all()

    result: list[CheatingLogOut] = []
    for log in logs:
        student = db.query(User).filter(User.user_id == log.student_id).first()
        exam = db.query(Examination).filter(Examination.exam_id == log.exam_id).first()
        result.append(
            CheatingLogOut(
                log_id=log.log_id,
                session_id=log.session_id,
                exam_id=log.exam_id,
                exam_title=exam.title if exam else "",
                student_id=log.student_id,
                student_name=student.full_name if student else "",
                roll_number=student.roll_number if student else None,
                event_type=log.event_type,
                details=log.details,
                auto_stopped=log.auto_stopped,
                detected_at=log.detected_at,
            )
        )
    return result
