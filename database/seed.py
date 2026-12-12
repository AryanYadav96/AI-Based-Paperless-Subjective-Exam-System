"""
Database seed script to populate realistic Computer Engineering department data
for quick testing & demo (Admin, HOD, Teacher, 5 Demo Students, Course, Subjective Exam & 5 Simple Questions).
Run: python -m database.seed
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.database import Base, SessionLocal, engine
from app.main import _ensure_sqlite_migrations
from app.models import Course, CourseEnrollment, Examination, Question, User, UserRole
from app.security import hash_password


def _get_or_create_user(db, *, username: str, full_name: str, role: UserRole, password: str, roll_number: str | None = None, email: str | None = None) -> User:
    existing = db.query(User).filter(User.username == username).first()
    if existing:
        return existing
    user = User(
        username=username,
        full_name=full_name,
        roll_number=roll_number,
        email=email,
        password_hash=hash_password(password),
        role=role,
        department="Computer Engineering",
    )
    db.add(user)
    db.flush()
    return user


def seed() -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_migrations()
    db = SessionLocal()
    try:
        _get_or_create_user(
            db,
            username="admin",
            full_name="System Administrator",
            email="admin@icem.edu.in",
            password="Admin@123",
            role=UserRole.admin,
        )
        _get_or_create_user(
            db,
            username="hod_comp",
            full_name="Dr. Vivek Jog",
            email="hod.comp@icem.edu.in",
            password="Hod@1234",
            role=UserRole.hod,
        )
        teacher = _get_or_create_user(
            db,
            username="teacher_shraddha",
            full_name="Mrs. Shraddha Suryawanshi",
            email="shraddha@icem.edu.in",
            password="Teacher@123",
            role=UserRole.teacher,
        )

        demo_students = [
            _get_or_create_user(db, username="sanket_15", full_name="Sanket Kapade", roll_number="15", email="sanket.kapade@icem.edu.in", password="Student@123", role=UserRole.student),
            _get_or_create_user(db, username="saideepak_16", full_name="SaiDeepak Vardi", roll_number="16", email="saideepak@icem.edu.in", password="Student@123", role=UserRole.student),
            _get_or_create_user(db, username="shubham_17", full_name="Shubham Zagade", roll_number="17", email="shubham.zagade@icem.edu.in", password="Student@123", role=UserRole.student),
            _get_or_create_user(db, username="aryan_18", full_name="Aryan Yadav", roll_number="18", email="aryan.yadav@icem.edu.in", password="Student@123", role=UserRole.student),
            _get_or_create_user(db, username="priya_19", full_name="Priya Sharma", roll_number="19", email="priya.sharma@icem.edu.in", password="Student@123", role=UserRole.student),
        ]

        course = db.query(Course).filter(Course.code == "CS401").first()
        if course is None:
            course = Course(
                code="CS401",
                name="Computer Engineering Fundamentals & AI",
                department="Computer Engineering",
                teacher_id=teacher.user_id,
            )
            db.add(course)
            db.flush()

        for st in demo_students:
            enrolled = db.query(CourseEnrollment).filter(
                CourseEnrollment.course_id == course.course_id,
                CourseEnrollment.student_id == st.user_id,
            ).first()
            if not enrolled:
                db.add(CourseEnrollment(course_id=course.course_id, student_id=st.user_id))

        exam_title = "Computer Engineering Subjective Test (5 Questions)"
        if db.query(Examination).filter(Examination.title == exam_title).first():
            db.commit()
            print("Database up to date with 5 demo students and 5-question exam.")
            return

        now = datetime.now(timezone.utc)
        exam = Examination(
            course_id=course.course_id,
            title=exam_title,
            description="Lab-based paperless subjective exam. 3 warnings are given before auto-submit on copy-paste or window switching.",
            created_by=teacher.user_id,
            duration_minutes=45,
            schedule_start=now - timedelta(hours=1),
            schedule_end=now + timedelta(hours=12),
            autosave_interval_sec=20,
            shuffle_questions=True,
            is_published=True,
        )
        db.add(exam)
        db.flush()

        db.add_all(
            [
                Question(
                    exam_id=exam.exam_id,
                    question_text="1. What is an Operating System? Mention any two main functions.",
                    max_marks=5.0,
                    model_answer=(
                        "An Operating System is system software that manages computer hardware and software resources. "
                        "Its main functions include process management, memory management, file system management, and device management."
                    ),
                    keywords=["system software", "hardware", "process management", "memory management"],
                    semantic_weight=0.7,
                    keyword_weight=0.3,
                    order_index=1,
                ),
                Question(
                    exam_id=exam.exam_id,
                    question_text="2. State two differences between RAM and ROM.",
                    max_marks=5.0,
                    model_answer=(
                        "RAM is volatile temporary memory used to store active programs and data while the computer is running. "
                        "ROM is non-volatile permanent memory that stores startup instructions like BIOS even when power is off."
                    ),
                    keywords=["volatile", "non-volatile", "temporary", "permanent"],
                    semantic_weight=0.7,
                    keyword_weight=0.3,
                    order_index=2,
                ),
                Question(
                    exam_id=exam.exam_id,
                    question_text="3. What is a Database Management System (DBMS)? Give two advantages.",
                    max_marks=5.0,
                    model_answer=(
                        "A DBMS is software used to store, retrieve, and manage structured data efficiently. "
                        "Two advantages are reduced data redundancy and improved data consistency and security."
                    ),
                    keywords=["structured data", "redundancy", "consistency", "security"],
                    semantic_weight=0.7,
                    keyword_weight=0.3,
                    order_index=3,
                ),
                Question(
                    exam_id=exam.exam_id,
                    question_text="4. Explain the difference between HTTP and HTTPS.",
                    max_marks=5.0,
                    model_answer=(
                        "HTTP transfers web data in plain text, whereas HTTPS uses SSL or TLS encryption to protect "
                        "data confidentiality and integrity between the browser and web server."
                    ),
                    keywords=["plain text", "encryption", "TLS", "browser"],
                    semantic_weight=0.7,
                    keyword_weight=0.3,
                    order_index=4,
                ),
                Question(
                    exam_id=exam.exam_id,
                    question_text="5. What is Natural Language Processing (NLP) and how does it help in online exams?",
                    max_marks=5.0,
                    model_answer=(
                        "Natural Language Processing is a branch of AI that enables computers to understand human language. "
                        "In online exams, NLP compares student answers against model answers using semantic similarity and keywords to assist grading."
                    ),
                    keywords=["human language", "semantic similarity", "model answers", "grading"],
                    semantic_weight=0.7,
                    keyword_weight=0.3,
                    order_index=5,
                ),
            ]
        )

        db.commit()
        print("Seeded ICEM Computer Engineering exam database with 5 students and 5 simple questions.")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
