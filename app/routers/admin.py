from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Course, CourseEnrollment, Examination, User, UserRole
from app.schemas import (
    CourseCreate,
    CourseOut,
    EnrollStudentsRequest,
    ExamOut,
    ExamScheduleUpdate,
    UserCreate,
    UserOut,
)
from app.security import hash_password, require_roles

router = APIRouter(prefix="/api/admin", tags=["Admin Management"])
admin_only = require_roles(UserRole.admin)


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    _admin: User = Depends(admin_only),
) -> User:
    if db.query(User).filter(User.username == payload.username.strip()).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists.")
    if payload.roll_number and db.query(User).filter(User.roll_number == payload.roll_number.strip()).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Roll number already exists.")

    user = User(
        username=payload.username.strip(),
        full_name=payload.full_name.strip(),
        roll_number=payload.roll_number.strip() if payload.roll_number else None,
        email=payload.email.strip() if payload.email else None,
        password_hash=hash_password(payload.password),
        role=payload.role,
        department=payload.department.strip(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.get("/users", response_model=list[UserOut])
def list_users(
    role: UserRole | None = None,
    db: Session = Depends(get_db),
    _admin: User = Depends(admin_only),
) -> list[User]:
    query = db.query(User)
    if role is not None:
        query = query.filter(User.role == role)
    return query.order_by(User.user_id.asc()).all()


@router.patch("/users/{user_id}/status", response_model=UserOut)
def toggle_user_status(
    user_id: int,
    is_active: bool,
    db: Session = Depends(get_db),
    _admin: User = Depends(admin_only),
) -> User:
    user = db.query(User).filter(User.user_id == user_id).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    user.is_active = is_active
    db.commit()
    db.refresh(user)
    return user


@router.post("/courses", response_model=CourseOut, status_code=status.HTTP_201_CREATED)
def create_course(
    payload: CourseCreate,
    db: Session = Depends(get_db),
    _admin: User = Depends(admin_only),
) -> Course:
    teacher = db.query(User).filter(User.user_id == payload.teacher_id, User.role == UserRole.teacher).first()
    if teacher is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned teacher not found.")
    if db.query(Course).filter(Course.code == payload.code.strip()).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Course code already exists.")

    course = Course(
        code=payload.code.strip(),
        name=payload.name.strip(),
        department=payload.department.strip(),
        teacher_id=payload.teacher_id,
    )
    db.add(course)
    db.commit()
    db.refresh(course)
    return course


@router.get("/courses", response_model=list[CourseOut])
def list_courses(
    db: Session = Depends(get_db),
    _admin: User = Depends(admin_only),
) -> list[Course]:
    return db.query(Course).order_by(Course.course_id.asc()).all()


@router.post("/courses/{course_id}/enroll", status_code=status.HTTP_200_OK)
def enroll_students(
    course_id: int,
    payload: EnrollStudentsRequest,
    db: Session = Depends(get_db),
    _admin: User = Depends(admin_only),
) -> dict[str, int]:
    course = db.query(Course).filter(Course.course_id == course_id).first()
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found.")

    added = 0
    for sid in payload.student_ids:
        student = db.query(User).filter(User.user_id == sid, User.role == UserRole.student).first()
        if student is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Student {sid} not found.")
        exists = (
            db.query(CourseEnrollment)
            .filter(CourseEnrollment.course_id == course_id, CourseEnrollment.student_id == sid)
            .first()
        )
        if not exists:
            db.add(CourseEnrollment(course_id=course_id, student_id=sid))
            added += 1
    db.commit()
    return {"course_id": course_id, "newly_enrolled": added}


@router.patch("/exams/{exam_id}/schedule", response_model=ExamOut)
def update_exam_schedule(
    exam_id: int,
    payload: ExamScheduleUpdate,
    db: Session = Depends(get_db),
    _admin: User = Depends(admin_only),
) -> ExamOut:
    exam = db.query(Examination).filter(Examination.exam_id == exam_id).first()
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Examination not found.")
    if payload.schedule_end <= payload.schedule_start:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid schedule window.")

    exam.schedule_start = payload.schedule_start
    exam.schedule_end = payload.schedule_end
    if payload.duration_minutes is not None:
        exam.duration_minutes = payload.duration_minutes
    db.commit()
    db.refresh(exam)

    total_marks = sum(q.max_marks for q in exam.questions)
    return ExamOut(
        **exam.__dict__,
        total_marks=round(total_marks, 2),
        question_count=len(exam.questions),
    )
