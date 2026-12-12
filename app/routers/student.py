from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.database import get_db
from app.models import (
    CheatingEventType,
    CheatingLog,
    CourseEnrollment,
    ExamSession,
    Examination,
    SessionStatus,
    StudentResponse,
    User,
    UserRole,
)
from app.schemas import (
    AutosaveRequest,
    AutosaveResponse,
    CheatingEventRequest,
    CheatingEventResponse,
    QuestionStudentOut,
    ScorecardOut,
    ScorecardQuestionItem,
    StartSessionResponse,
    SubmitExamRequest,
    SubmitExamResponse,
)
from app.security import ensure_utc, require_roles, sanitize_text
from app.services.grading_service import evaluate_session_async

router = APIRouter(prefix="/api/student", tags=["Student Exam Portal"])
student_only = require_roles(UserRole.student)

SEVERE_CHEATING_EVENTS = {
    CheatingEventType.tab_switch,
    CheatingEventType.window_blur,
    CheatingEventType.visibility_hidden,
    CheatingEventType.copy_attempt,
    CheatingEventType.paste_attempt,
    CheatingEventType.cut_attempt,
    CheatingEventType.before_unload,
}


def _compute_grade(pct: float) -> str:
    if pct >= 90:
        return "O"
    if pct >= 80:
        return "A+"
    if pct >= 70:
        return "A"
    if pct >= 60:
        return "B+"
    if pct >= 50:
        return "B"
    if pct >= 40:
        return "C"
    return "F"


def _remaining_seconds(expires_at: datetime, now: datetime) -> int:
    delta = (ensure_utc(expires_at) - ensure_utc(now)).total_seconds()
    return max(0, int(delta))


def _check_student_exam_access(db: Session, exam: Examination, student: User) -> None:
    if not exam.is_published:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Examination is not published.")
    if exam.course_id is not None:
        enrolled = (
            db.query(CourseEnrollment)
            .filter(CourseEnrollment.course_id == exam.course_id, CourseEnrollment.student_id == student.user_id)
            .first()
        )
        if enrolled is None:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You are not enrolled in this course.")


@router.get("/exams")
def list_available_exams(
    db: Session = Depends(get_db),
    current_student: User = Depends(student_only),
) -> list[dict]:
    enrolled_course_ids = {
        e.course_id
        for e in db.query(CourseEnrollment).filter(CourseEnrollment.student_id == current_student.user_id).all()
    }
    exams = (
        db.query(Examination)
        .options(joinedload(Examination.questions))
        .filter(Examination.is_published.is_(True))
        .order_by(Examination.schedule_start.asc())
        .all()
    )
    sessions_by_exam = {
        s.exam_id: s
        for s in db.query(ExamSession).filter(ExamSession.student_id == current_student.user_id).all()
    }

    output: list[dict] = []
    for ex in exams:
        if ex.course_id is not None and ex.course_id not in enrolled_course_ids:
            continue
        sess = sessions_by_exam.get(ex.exam_id)
        output.append(
            {
                "exam_id": ex.exam_id,
                "course_id": ex.course_id,
                "title": ex.title,
                "description": ex.description,
                "duration_minutes": ex.duration_minutes,
                "schedule_start": ex.schedule_start,
                "schedule_end": ex.schedule_end,
                "autosave_interval_sec": ex.autosave_interval_sec,
                "question_count": len(ex.questions),
                "total_marks": round(sum(q.max_marks for q in ex.questions), 2),
                "results_published": ex.results_published,
                "session_id": sess.session_id if sess else None,
                "session_status": sess.status.value if sess else None,
            }
        )
    return output


@router.post("/exams/{exam_id}/start", response_model=StartSessionResponse)
def start_or_resume_exam(
    exam_id: int,
    db: Session = Depends(get_db),
    current_student: User = Depends(student_only),
) -> StartSessionResponse:
    exam = db.query(Examination).options(joinedload(Examination.questions)).filter(Examination.exam_id == exam_id).first()
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Examination not found.")
    _check_student_exam_access(db, exam, current_student)

    now = datetime.now(timezone.utc)
    if now < ensure_utc(exam.schedule_start):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Examination window has not started yet.")

    session = (
        db.query(ExamSession)
        .options(joinedload(ExamSession.responses))
        .filter(ExamSession.exam_id == exam_id, ExamSession.student_id == current_student.user_id)
        .first()
    )

    if session is None:
        if now > ensure_utc(exam.schedule_end):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Examination window has closed.")
        q_ids = [q.question_id for q in exam.questions]
        if exam.shuffle_questions and len(q_ids) > 1:
            rng = random.Random(f"{exam.exam_id}-{current_student.user_id}-{now.timestamp()}")
            rng.shuffle(q_ids)

        expires_at = min(now + timedelta(minutes=exam.duration_minutes), ensure_utc(exam.schedule_end))
        session = ExamSession(
            exam_id=exam.exam_id,
            student_id=current_student.user_id,
            question_order=q_ids,
            status=SessionStatus.in_progress,
            started_at=now,
            expires_at=expires_at,
        )
        db.add(session)
        db.commit()
        db.refresh(session)
    else:
        if session.status == SessionStatus.auto_stopped_cheating:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Exam was auto-stopped due to cheating detection ({session.stop_reason}).",
            )
        if session.status in (SessionStatus.submitted, SessionStatus.timed_out):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam has already been submitted.")

    questions_map = {q.question_id: q for q in exam.questions}
    ordered_questions = [
        QuestionStudentOut(
            question_id=questions_map[qid].question_id,
            question_text=questions_map[qid].question_text,
            max_marks=questions_map[qid].max_marks,
        )
        for qid in session.question_order
        if qid in questions_map
    ]
    saved_answers = {r.question_id: r.answer_text for r in session.responses}

    return StartSessionResponse(
        session_id=session.session_id,
        exam_id=exam.exam_id,
        exam_title=exam.title,
        status=session.status,
        started_at=session.started_at,
        expires_at=session.expires_at,
        remaining_seconds=_remaining_seconds(session.expires_at, now),
        autosave_interval_sec=exam.autosave_interval_sec,
        warning_count=session.warning_count,
        max_warnings=settings.MAX_CHEATING_WARNINGS,
        questions=ordered_questions,
        saved_answers=saved_answers,
    )


def _get_student_session_for_write(db: Session, session_id: int, student: User) -> ExamSession:
    session = (
        db.query(ExamSession)
        .options(joinedload(ExamSession.examination).joinedload(Examination.questions))
        .filter(ExamSession.session_id == session_id, ExamSession.student_id == student.user_id)
        .first()
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    if session.status == SessionStatus.auto_stopped_cheating:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Session locked: examination was auto-stopped due to cheating violation.",
        )
    if session.status in (SessionStatus.submitted, SessionStatus.timed_out):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Session already finalized.")
    return session


@router.put("/sessions/{session_id}/autosave", response_model=AutosaveResponse)
def autosave_answer(
    session_id: int,
    payload: AutosaveRequest,
    db: Session = Depends(get_db),
    current_student: User = Depends(student_only),
) -> AutosaveResponse:
    """Fast background autosave endpoint (<500ms latency, SRS 6.1 & 6.4)."""
    session = _get_student_session_for_write(db, session_id, current_student)
    now = datetime.now(timezone.utc)
    if now > ensure_utc(session.expires_at):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Exam timer has expired; please submit.")

    valid_qids = {q.question_id for q in session.examination.questions}
    if payload.question_id not in valid_qids:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question does not belong to this exam.")

    clean_text = sanitize_text(payload.answer_text)
    word_count = len(clean_text.split()) if clean_text else 0

    resp = (
        db.query(StudentResponse)
        .filter(StudentResponse.session_id == session_id, StudentResponse.question_id == payload.question_id)
        .first()
    )
    if resp is None:
        resp = StudentResponse(
            session_id=session_id,
            question_id=payload.question_id,
            student_id=current_student.user_id,
            answer_text=clean_text,
            word_count=word_count,
            last_autosaved_at=now,
            is_final=False,
        )
        db.add(resp)
    else:
        resp.answer_text = clean_text
        resp.word_count = word_count
        resp.last_autosaved_at = now

    db.commit()
    db.refresh(resp)
    return AutosaveResponse(
        response_id=resp.response_id,
        question_id=resp.question_id,
        word_count=resp.word_count,
        last_autosaved_at=resp.last_autosaved_at,
        remaining_seconds=_remaining_seconds(session.expires_at, now),
    )


@router.post("/sessions/{session_id}/cheating-event", response_model=CheatingEventResponse)
def report_cheating_event(
    session_id: int,
    payload: CheatingEventRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_student: User = Depends(student_only),
) -> CheatingEventResponse:
    """
    Logs client-side anti-cheating violations (tab switch, visibility hidden, copy/paste/cut, beforeunload).
    Auto-stops the exam on severe violations (Presentation Slide 6, 9, 10).
    """
    session = (
        db.query(ExamSession)
        .options(joinedload(ExamSession.examination).joinedload(Examination.questions))
        .filter(ExamSession.session_id == session_id, ExamSession.student_id == current_student.user_id)
        .first()
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")

    now = datetime.now(timezone.utc)
    max_warnings = settings.MAX_CHEATING_WARNINGS
    is_severe = payload.event_type in SEVERE_CHEATING_EVENTS

    if is_severe and session.status == SessionStatus.in_progress:
        session.warning_count += 1

    should_auto_stop = (
        settings.AUTO_STOP_ON_CHEATING
        and is_severe
        and session.status == SessionStatus.in_progress
        and session.warning_count > max_warnings
    )

    log = CheatingLog(
        session_id=session.session_id,
        student_id=current_student.user_id,
        exam_id=session.exam_id,
        event_type=payload.event_type,
        details=sanitize_text(payload.details) if payload.details else None,
        auto_stopped=should_auto_stop,
        detected_at=now,
    )
    db.add(log)

    if should_auto_stop:
        # Save any current answers sent at the moment of violation before auto-submitting
        valid_qids = {q.question_id for q in session.examination.questions}
        for item in payload.answers:
            if item.question_id not in valid_qids:
                continue
            clean_text = sanitize_text(item.answer_text)
            word_count = len(clean_text.split()) if clean_text else 0
            resp = (
                db.query(StudentResponse)
                .filter(
                    StudentResponse.session_id == session.session_id,
                    StudentResponse.question_id == item.question_id,
                )
                .first()
            )
            if resp is None:
                db.add(
                    StudentResponse(
                        session_id=session.session_id,
                        question_id=item.question_id,
                        student_id=current_student.user_id,
                        answer_text=clean_text,
                        word_count=word_count,
                        last_autosaved_at=now,
                        submitted_at=now,
                        is_final=True,
                    )
                )
            else:
                resp.answer_text = clean_text
                resp.word_count = word_count
                resp.submitted_at = now
                resp.is_final = True

        session.status = SessionStatus.auto_stopped_cheating
        session.submitted_at = now
        session.stop_reason = f"Exceeded {max_warnings} warnings ({payload.event_type.value})"
        # Freeze any other autosaved responses and queue NLP evaluation
        saved = db.query(StudentResponse).filter(StudentResponse.session_id == session.session_id).all()
        for r in saved:
            r.is_final = True
            if r.submitted_at is None:
                r.submitted_at = now

    db.commit()
    db.refresh(log)

    remaining_warnings = max(0, max_warnings - session.warning_count)
    if should_auto_stop:
        background_tasks.add_task(evaluate_session_async, session.session_id)
        msg = (
            f"Maximum {max_warnings} warnings exceeded ({payload.event_type.value}). "
            "Your examination has been auto-stopped and submitted."
        )
    elif is_severe:
        if session.warning_count == max_warnings:
            msg = (
                f"Final Warning ({session.warning_count}/{max_warnings}): "
                f"'{payload.event_type.value}' is not allowed! Next violation will auto-submit your exam."
            )
        else:
            msg = (
                f"Warning {session.warning_count}/{max_warnings}: "
                f"'{payload.event_type.value}' is not allowed. {remaining_warnings} warning(s) remaining before auto-submit."
            )
    else:
        msg = f"Violation '{payload.event_type.value}' logged."

    return CheatingEventResponse(
        log_id=log.log_id,
        session_id=session.session_id,
        event_type=log.event_type,
        warning_count=session.warning_count,
        max_warnings=max_warnings,
        remaining_warnings=remaining_warnings,
        auto_stopped=should_auto_stop,
        session_status=session.status,
        message=msg,
    )


@router.post("/sessions/{session_id}/submit", response_model=SubmitExamResponse)
def submit_exam(
    session_id: int,
    payload: SubmitExamRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_student: User = Depends(student_only),
) -> SubmitExamResponse:
    session = _get_student_session_for_write(db, session_id, current_student)
    now = datetime.now(timezone.utc)
    valid_qids = {q.question_id for q in session.examination.questions}

    for item in payload.answers:
        if item.question_id not in valid_qids:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Question {item.question_id} does not belong to this exam.",
            )
        clean_text = sanitize_text(item.answer_text)
        word_count = len(clean_text.split()) if clean_text else 0
        resp = (
            db.query(StudentResponse)
            .filter(StudentResponse.session_id == session_id, StudentResponse.question_id == item.question_id)
            .first()
        )
        if resp is None:
            resp = StudentResponse(
                session_id=session_id,
                question_id=item.question_id,
                student_id=current_student.user_id,
                answer_text=clean_text,
                word_count=word_count,
                last_autosaved_at=now,
                submitted_at=now,
                is_final=True,
            )
            db.add(resp)
        else:
            resp.answer_text = clean_text
            resp.word_count = word_count
            resp.submitted_at = now
            resp.is_final = True

    # Also finalize any previously autosaved responses not repeated in payload
    for resp in db.query(StudentResponse).filter(StudentResponse.session_id == session_id).all():
        resp.is_final = True
        if resp.submitted_at is None:
            resp.submitted_at = now

    expired = now > ensure_utc(session.expires_at)
    session.status = SessionStatus.timed_out if expired else SessionStatus.submitted
    session.submitted_at = now
    db.commit()
    db.refresh(session)

    # Queue asynchronous NLP grading task (SRS 6.6)
    background_tasks.add_task(evaluate_session_async, session.session_id)

    return SubmitExamResponse(
        session_id=session.session_id,
        status=session.status,
        submitted_at=session.submitted_at,
        total_ai_score=session.total_ai_score,
        total_final_score=session.total_final_score,
        is_graded=session.is_graded,
        message="Answers submitted successfully. NLP evaluation queued.",
    )


@router.get("/sessions/{session_id}/scorecard", response_model=ScorecardOut)
def get_student_scorecard(
    session_id: int,
    db: Session = Depends(get_db),
    current_student: User = Depends(student_only),
) -> ScorecardOut:
    session = (
        db.query(ExamSession)
        .options(
            joinedload(ExamSession.student),
            joinedload(ExamSession.examination).joinedload(Examination.questions),
            joinedload(ExamSession.responses).joinedload(StudentResponse.evaluation),
        )
        .filter(ExamSession.session_id == session_id, ExamSession.student_id == current_student.user_id)
        .first()
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam session not found.")
    if not session.examination.results_published:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Results have not been published yet.")

    q_map = {q.question_id: q for q in session.examination.questions}
    total_max = round(sum(q.max_marks for q in session.examination.questions), 2)
    pct = round((session.total_final_score / total_max) * 100, 2) if total_max > 0 else 0.0

    items: list[ScorecardQuestionItem] = []
    for resp in session.responses:
        q = q_map.get(resp.question_id)
        if q is None or resp.evaluation is None:
            continue
        ev = resp.evaluation
        items.append(
            ScorecardQuestionItem(
                question_id=q.question_id,
                question_text=q.question_text,
                max_marks=q.max_marks,
                student_answer=resp.answer_text,
                ai_suggested_score=ev.ai_suggested_score,
                final_score=ev.final_score,
                matched_keywords=ev.matched_keywords or [],
                missing_keywords=ev.missing_keywords or [],
                teacher_override=ev.teacher_override,
                teacher_feedback=ev.teacher_feedback,
            )
        )

    return ScorecardOut(
        session_id=session.session_id,
        exam_id=session.exam_id,
        exam_title=session.examination.title,
        student_id=session.student_id,
        student_name=session.student.full_name,
        roll_number=session.student.roll_number,
        department=session.student.department,
        status=session.status,
        submitted_at=session.submitted_at,
        total_max_marks=total_max,
        total_final_score=session.total_final_score,
        percentage=pct,
        grade_letter=_compute_grade(pct),
        items=items,
    )
