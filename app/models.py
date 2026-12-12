from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserRole(str, enum.Enum):
    student = "student"
    teacher = "teacher"
    hod = "hod"
    admin = "admin"


class SessionStatus(str, enum.Enum):
    in_progress = "in_progress"
    submitted = "submitted"
    auto_stopped_cheating = "auto_stopped_cheating"
    timed_out = "timed_out"


class CheatingEventType(str, enum.Enum):
    tab_switch = "tab_switch"
    window_blur = "window_blur"
    visibility_hidden = "visibility_hidden"
    copy_attempt = "copy_attempt"
    paste_attempt = "paste_attempt"
    cut_attempt = "cut_attempt"
    right_click = "right_click"
    before_unload = "before_unload"


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    roll_number: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(150), unique=True, nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole, name="user_role"), nullable=False, index=True)
    department: Mapped[str] = mapped_column(String(120), default="Computer Engineering")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    created_exams: Mapped[list["Examination"]] = relationship("Examination", back_populates="creator")
    taught_courses: Mapped[list["Course"]] = relationship("Course", back_populates="teacher")
    enrollments: Mapped[list["CourseEnrollment"]] = relationship("CourseEnrollment", back_populates="student")
    exam_sessions: Mapped[list["ExamSession"]] = relationship("ExamSession", back_populates="student")


class Course(Base):
    __tablename__ = "courses"

    course_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    department: Mapped[str] = mapped_column(String(120), default="Computer Engineering", nullable=False)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    teacher: Mapped["User"] = relationship("User", back_populates="taught_courses")
    enrollments: Mapped[list["CourseEnrollment"]] = relationship(
        "CourseEnrollment", back_populates="course", cascade="all, delete-orphan"
    )
    examinations: Mapped[list["Examination"]] = relationship("Examination", back_populates="course")


class CourseEnrollment(Base):
    __tablename__ = "course_enrollments"
    __table_args__ = (UniqueConstraint("course_id", "student_id", name="uq_course_student"),)

    enrollment_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.course_id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    enrolled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    course: Mapped["Course"] = relationship("Course", back_populates="enrollments")
    student: Mapped["User"] = relationship("User", back_populates="enrollments")


class Examination(Base):
    __tablename__ = "examinations"

    exam_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.course_id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    schedule_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    schedule_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    autosave_interval_sec: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    shuffle_questions: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    results_published: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    course: Mapped["Course | None"] = relationship("Course", back_populates="examinations")
    creator: Mapped["User"] = relationship("User", back_populates="created_exams")
    questions: Mapped[list["Question"]] = relationship(
        "Question", back_populates="examination", cascade="all, delete-orphan", order_by="Question.order_index"
    )
    sessions: Mapped[list["ExamSession"]] = relationship(
        "ExamSession", back_populates="examination", cascade="all, delete-orphan"
    )


class Question(Base):
    __tablename__ = "questions"

    question_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("examinations.exam_id", ondelete="CASCADE"), nullable=False, index=True)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    max_marks: Mapped[float] = mapped_column(Float, nullable=False)
    model_answer: Mapped[str] = mapped_column(Text, nullable=False)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    semantic_weight: Mapped[float] = mapped_column(Float, default=0.7, nullable=False)
    keyword_weight: Mapped[float] = mapped_column(Float, default=0.3, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    examination: Mapped["Examination"] = relationship("Examination", back_populates="questions")
    responses: Mapped[list["StudentResponse"]] = relationship(
        "StudentResponse", back_populates="question", cascade="all, delete-orphan"
    )


class ExamSession(Base):
    __tablename__ = "exam_sessions"
    __table_args__ = (UniqueConstraint("exam_id", "student_id", name="uq_exam_student_session"),)

    session_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("examinations.exam_id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    question_order: Mapped[list[int]] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[SessionStatus] = mapped_column(
        Enum(SessionStatus, name="session_status"), default=SessionStatus.in_progress, nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    warning_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_ai_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_final_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_graded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    examination: Mapped["Examination"] = relationship("Examination", back_populates="sessions")
    student: Mapped["User"] = relationship("User", back_populates="exam_sessions")
    responses: Mapped[list["StudentResponse"]] = relationship(
        "StudentResponse", back_populates="session", cascade="all, delete-orphan"
    )
    cheating_logs: Mapped[list["CheatingLog"]] = relationship(
        "CheatingLog", back_populates="session", cascade="all, delete-orphan"
    )


class StudentResponse(Base):
    __tablename__ = "student_responses"
    __table_args__ = (UniqueConstraint("session_id", "question_id", name="uq_session_question"),)

    response_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("exam_sessions.session_id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.question_id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False)
    answer_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_autosaved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_final: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    session: Mapped["ExamSession"] = relationship("ExamSession", back_populates="responses")
    question: Mapped["Question"] = relationship("Question", back_populates="responses")
    evaluation: Mapped["EvaluationResult | None"] = relationship(
        "EvaluationResult", back_populates="response", uselist=False, cascade="all, delete-orphan"
    )


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"

    eval_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    response_id: Mapped[int] = mapped_column(
        ForeignKey("student_responses.response_id", ondelete="CASCADE"), unique=True, nullable=False
    )
    semantic_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    keyword_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    matched_keywords: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    missing_keywords: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    highlighted_spans: Mapped[list[dict]] = mapped_column(JSON, default=list, nullable=False)
    ai_suggested_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    final_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    teacher_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    teacher_feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    response: Mapped["StudentResponse"] = relationship("StudentResponse", back_populates="evaluation")
    audit_logs: Mapped[list["OverrideAuditLog"]] = relationship(
        "OverrideAuditLog", back_populates="evaluation", cascade="all, delete-orphan"
    )


class OverrideAuditLog(Base):
    __tablename__ = "override_audit_logs"

    audit_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    eval_id: Mapped[int] = mapped_column(ForeignKey("evaluation_results.eval_id", ondelete="CASCADE"), nullable=False)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)
    previous_score: Mapped[float] = mapped_column(Float, nullable=False)
    new_score: Mapped[float] = mapped_column(Float, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    evaluation: Mapped["EvaluationResult"] = relationship("EvaluationResult", back_populates="audit_logs")


class CheatingLog(Base):
    __tablename__ = "cheating_logs"

    log_id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("exam_sessions.session_id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("examinations.exam_id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[CheatingEventType] = mapped_column(Enum(CheatingEventType, name="cheating_event_type"), nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_stopped: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    session: Mapped["ExamSession"] = relationship("ExamSession", back_populates="cheating_logs")
