from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models import CheatingEventType, SessionStatus, UserRole


# ---------------- Auth & Users ---------------- #
class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    full_name: str = Field(min_length=2, max_length=150)
    roll_number: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=150)
    password: str = Field(min_length=6, max_length=128)
    role: UserRole = UserRole.student
    department: str = "Computer Engineering"


class UserOut(BaseModel):
    user_id: int
    username: str
    full_name: str
    roll_number: str | None
    email: str | None
    role: UserRole
    department: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class LoginRequest(BaseModel):
    username: str
    password: str


class StudentQuickLoginRequest(BaseModel):
    """Supports Student login via Name + Roll Number (Presentation Slide 9 & 11)."""

    full_name: str = Field(min_length=2)
    roll_number: str = Field(min_length=1)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------------- Courses & Enrollment ---------------- #
class CourseCreate(BaseModel):
    code: str = Field(min_length=2, max_length=30)
    name: str = Field(min_length=2, max_length=150)
    department: str = "Computer Engineering"
    teacher_id: int


class CourseOut(BaseModel):
    course_id: int
    code: str
    name: str
    department: str
    teacher_id: int
    created_at: datetime

    model_config = {"from_attributes": True}


class EnrollStudentsRequest(BaseModel):
    student_ids: list[int] = Field(min_length=1)


# ---------------- Exams & Questions ---------------- #
class QuestionCreate(BaseModel):
    question_text: str = Field(min_length=5)
    max_marks: float = Field(gt=0)
    model_answer: str = Field(min_length=3)
    keywords: list[str] = Field(default_factory=list)
    semantic_weight: float = Field(default=0.7, ge=0, le=1)
    keyword_weight: float = Field(default=0.3, ge=0, le=1)
    order_index: int = 0


class QuestionTeacherOut(BaseModel):
    question_id: int
    exam_id: int
    question_text: str
    max_marks: float
    model_answer: str
    keywords: list[str]
    semantic_weight: float
    keyword_weight: float
    order_index: int

    model_config = {"from_attributes": True}


class QuestionStudentOut(BaseModel):
    """Excludes model_answer and rubric keywords so students never see grading keys."""

    question_id: int
    question_text: str
    max_marks: float


class ExamCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str | None = None
    course_id: int | None = None
    duration_minutes: int = Field(gt=0, le=360)
    schedule_start: datetime
    schedule_end: datetime
    autosave_interval_sec: int = Field(default=20, ge=10, le=60)
    shuffle_questions: bool = True
    is_published: bool = False

    @field_validator("schedule_end")
    @classmethod
    def check_schedule_window(cls, v: datetime, info) -> datetime:
        start = info.data.get("schedule_start")
        if start and v <= start:
            raise ValueError("schedule_end must be after schedule_start")
        return v


class ExamScheduleUpdate(BaseModel):
    schedule_start: datetime
    schedule_end: datetime
    duration_minutes: int | None = Field(default=None, gt=0, le=360)


class ExamOut(BaseModel):
    exam_id: int
    course_id: int | None
    title: str
    description: str | None
    created_by: int
    duration_minutes: int
    schedule_start: datetime
    schedule_end: datetime
    autosave_interval_sec: int
    shuffle_questions: bool
    is_published: bool
    results_published: bool
    created_at: datetime
    total_marks: float = 0.0
    question_count: int = 0

    model_config = {"from_attributes": True}


# ---------------- Student Exam Session, Autosave, Anti-Cheating ---------------- #
class StartSessionResponse(BaseModel):
    session_id: int
    exam_id: int
    exam_title: str
    status: SessionStatus
    started_at: datetime
    expires_at: datetime
    remaining_seconds: int
    autosave_interval_sec: int
    warning_count: int = 0
    max_warnings: int = 3
    questions: list[QuestionStudentOut]
    saved_answers: dict[int, str]


class AutosaveRequest(BaseModel):
    question_id: int
    answer_text: str = ""


class AutosaveResponse(BaseModel):
    response_id: int
    question_id: int
    word_count: int
    last_autosaved_at: datetime
    remaining_seconds: int


class AnswerSubmitItem(BaseModel):
    question_id: int
    answer_text: str = ""


class SubmitExamRequest(BaseModel):
    answers: list[AnswerSubmitItem] = Field(default_factory=list)


class CheatingEventRequest(BaseModel):
    event_type: CheatingEventType
    details: str | None = None
    answers: list[AnswerSubmitItem] = Field(default_factory=list)


class CheatingEventResponse(BaseModel):
    log_id: int
    session_id: int
    event_type: CheatingEventType
    warning_count: int
    max_warnings: int
    remaining_warnings: int
    auto_stopped: bool
    session_status: SessionStatus
    message: str


class SubmitExamResponse(BaseModel):
    session_id: int
    status: SessionStatus
    submitted_at: datetime
    total_ai_score: float
    total_final_score: float
    is_graded: bool
    message: str


# ---------------- Evaluation, Teacher Review & Scorecard ---------------- #
class EvaluationDetailOut(BaseModel):
    eval_id: int
    response_id: int
    question_id: int
    question_text: str
    max_marks: float
    model_answer: str
    rubric_keywords: list[str]
    student_answer: str
    semantic_score: float
    keyword_score: float
    matched_keywords: list[str]
    missing_keywords: list[str]
    highlighted_spans: list[dict[str, Any]]
    ai_suggested_score: float
    final_score: float
    teacher_override: bool
    teacher_feedback: str | None
    reviewed_at: datetime | None


class SessionReviewOut(BaseModel):
    session_id: int
    exam_id: int
    exam_title: str
    student_id: int
    student_name: str
    roll_number: str | None
    status: SessionStatus
    stop_reason: str | None
    started_at: datetime
    submitted_at: datetime | None
    total_max_marks: float
    total_ai_score: float
    total_final_score: float
    is_graded: bool
    cheating_events_count: int
    evaluations: list[EvaluationDetailOut]


class TeacherOverrideRequest(BaseModel):
    final_score: float = Field(ge=0)
    teacher_feedback: str | None = None
    reason: str | None = None


class ScorecardQuestionItem(BaseModel):
    question_id: int
    question_text: str
    max_marks: float
    student_answer: str
    ai_suggested_score: float
    final_score: float
    matched_keywords: list[str]
    missing_keywords: list[str]
    teacher_override: bool
    teacher_feedback: str | None


class ScorecardOut(BaseModel):
    session_id: int
    exam_id: int
    exam_title: str
    student_id: int
    student_name: str
    roll_number: str | None
    department: str
    status: SessionStatus
    submitted_at: datetime | None
    total_max_marks: float
    total_final_score: float
    percentage: float
    grade_letter: str
    items: list[ScorecardQuestionItem]


class CheatingLogOut(BaseModel):
    log_id: int
    session_id: int
    exam_id: int
    exam_title: str
    student_id: int
    student_name: str
    roll_number: str | None
    event_type: CheatingEventType
    details: str | None
    auto_stopped: bool
    detected_at: datetime
