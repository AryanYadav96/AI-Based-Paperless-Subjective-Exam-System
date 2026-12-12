from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app import database as app_database
from app.database import Base, get_db
from app.main import app
from app.models import OverrideAuditLog
from nlp_service.main import app as nlp_app


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test_exam.db"
    test_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(test_engine, "connect")
    def _fk_pragma(dbapi_connection, _):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    orig_session_local = app_database.SessionLocal
    app_database.SessionLocal = TestingSessionLocal

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as tc:
        yield tc, TestingSessionLocal

    app.dependency_overrides.clear()
    app_database.SessionLocal = orig_session_local
    test_engine.dispose()


def test_decoupled_nlp_microservice():
    with TestClient(nlp_app) as nlp_client:
        health = nlp_client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        eval_resp = nlp_client.post(
            "/evaluate",
            json={
                "response_id": 101,
                "student_answer": (
                    "Sentence-BERT applies a Siamese network with pooling to build sentence embeddings "
                    "so cosine similarity can be computed rapidly."
                ),
                "model_answer": (
                    "Sentence-BERT uses a Siamese network architecture with pooling to generate fixed-size "
                    "sentence embeddings for fast cosine similarity computation."
                ),
                "keywords": ["Siamese network", "sentence embeddings", "cosine similarity", "pooling"],
                "max_marks": 10.0,
            },
        )
        assert eval_resp.status_code == 200
        data = eval_resp.json()
        assert data["semantic_score"] > 0.65
        assert data["keyword_score"] == 1.0
        assert data["ai_suggested_score"] >= 7.5
        assert len(data["highlighted_spans"]) >= 4

        offtopic_resp = nlp_client.post(
            "/evaluate",
            json={
                "response_id": 103,
                "student_answer": "Photosynthesis converts sunlight into chemical energy inside plant chloroplasts.",
                "model_answer": "Sentence-BERT uses a Siamese network architecture with pooling.",
                "keywords": ["Siamese network", "pooling"],
                "max_marks": 10.0,
            },
        )
        assert offtopic_resp.status_code == 200
        assert offtopic_resp.json()["semantic_score"] < 0.2
        assert offtopic_resp.json()["keyword_score"] == 0.0

        blank_resp = nlp_client.post(
            "/evaluate",
            json={
                "response_id": 102,
                "student_answer": "   ",
                "model_answer": "Some model answer.",
                "keywords": ["key1"],
                "max_marks": 5.0,
            },
        )
        assert blank_resp.status_code == 200
        assert blank_resp.json()["ai_suggested_score"] == 0.0


def test_full_examination_lifecycle_and_rbac(client):
    tc, TestingSessionLocal = client

    # 1. Register Admin, Teacher, HOD, and two Students
    for payload in [
        {
            "username": "admin1",
            "full_name": "Admin User",
            "password": "Password123",
            "role": "admin",
        },
        {
            "username": "teacher1",
            "full_name": "Mrs. Shraddha Suryawanshi",
            "password": "Password123",
            "role": "teacher",
        },
        {
            "username": "hod1",
            "full_name": "Dr. Vivek Jog",
            "password": "Password123",
            "role": "hod",
        },
        {
            "username": "sanket15",
            "full_name": "Sanket Kapade",
            "roll_number": "15",
            "password": "Password123",
            "role": "student",
        },
        {
            "username": "cheater99",
            "full_name": "Test Student Two",
            "roll_number": "99",
            "password": "Password123",
            "role": "student",
        },
    ]:
        r = tc.post("/api/auth/register", json=payload)
        assert r.status_code == 201, r.text

    admin_tok = tc.post("/api/auth/login", json={"username": "admin1", "password": "Password123"}).json()["access_token"]
    teacher_tok = tc.post("/api/auth/login", json={"username": "teacher1", "password": "Password123"}).json()["access_token"]
    hod_tok = tc.post("/api/auth/login", json={"username": "hod1", "password": "Password123"}).json()["access_token"]

    # Student 1 logs in via Name + Roll Number (Presentation Slide 9 & 11)
    s1_login = tc.post("/api/auth/student-login", json={"full_name": "Sanket Kapade", "roll_number": "15"})
    assert s1_login.status_code == 200
    s1_tok = s1_login.json()["access_token"]
    s1_id = s1_login.json()["user"]["user_id"]

    s2_login = tc.post("/api/auth/student-login", json={"full_name": "Test Student Two", "roll_number": "99"})
    assert s2_login.status_code == 200
    s2_tok = s2_login.json()["access_token"]
    s2_id = s2_login.json()["user"]["user_id"]

    # 2. Admin creates Course & enrolls both students
    teacher_id = tc.get("/api/auth/me", headers={"Authorization": f"Bearer {teacher_tok}"}).json()["user_id"]
    course_resp = tc.post(
        "/api/admin/courses",
        json={"code": "CS401", "name": "NLP & AI", "teacher_id": teacher_id},
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert course_resp.status_code == 201
    course_id = course_resp.json()["course_id"]

    enroll_resp = tc.post(
        f"/api/admin/courses/{course_id}/enroll",
        json={"student_ids": [s1_id, s2_id]},
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert enroll_resp.status_code == 200
    assert enroll_resp.json()["newly_enrolled"] == 2

    # 3. Teacher creates Exam, adds 3 subjective questions, publishes exam
    now = datetime.now(timezone.utc)
    exam_resp = tc.post(
        "/api/teacher/exams",
        json={
            "title": "Subjective NLP Assessment",
            "course_id": course_id,
            "duration_minutes": 45,
            "schedule_start": (now - timedelta(minutes=10)).isoformat(),
            "schedule_end": (now + timedelta(hours=2)).isoformat(),
            "autosave_interval_sec": 20,
            "shuffle_questions": True,
        },
        headers={"Authorization": f"Bearer {teacher_tok}"},
    )
    assert exam_resp.status_code == 201
    exam_id = exam_resp.json()["exam_id"]

    questions_data = [
        {
            "question_text": "Explain Sentence-BERT architecture.",
            "max_marks": 10,
            "model_answer": "Sentence-BERT uses Siamese networks and pooling to compute fixed sentence embeddings for cosine similarity.",
            "keywords": ["Siamese", "sentence embeddings", "cosine similarity", "pooling"],
            "order_index": 1,
        },
        {
            "question_text": "What is self-attention in Transformers?",
            "max_marks": 10,
            "model_answer": "Self-attention relates tokens in a sequence using Query, Key, and Value matrices in parallel.",
            "keywords": ["Query", "Key", "Value", "parallel"],
            "order_index": 2,
        },
        {
            "question_text": "Why use bcrypt for password storage?",
            "max_marks": 5,
            "model_answer": "Bcrypt uses adaptive salting and key stretching to resist brute-force and rainbow table attacks.",
            "keywords": ["salting", "brute-force"],
            "order_index": 3,
        },
    ]
    q_ids = []
    for qd in questions_data:
        qr = tc.post(
            f"/api/teacher/exams/{exam_id}/questions",
            json=qd,
            headers={"Authorization": f"Bearer {teacher_tok}"},
        )
        assert qr.status_code == 201
        q_ids.append(qr.json()["question_id"])

    pub_resp = tc.post(f"/api/teacher/exams/{exam_id}/publish", headers={"Authorization": f"Bearer {teacher_tok}"})
    assert pub_resp.status_code == 200
    assert pub_resp.json()["is_published"] is True
    assert pub_resp.json()["total_marks"] == 25.0

    # Teacher searches students by name
    search_resp = tc.get("/api/teacher/students/search?q=Sanket", headers={"Authorization": f"Bearer {teacher_tok}"})
    assert search_resp.status_code == 200
    assert len(search_resp.json()) == 1
    assert search_resp.json()[0]["roll_number"] == "15"

    # 4. Student 1 starts exam -> verifies model_answer is NOT exposed
    start1 = tc.post(f"/api/student/exams/{exam_id}/start", headers={"Authorization": f"Bearer {s1_tok}"})
    assert start1.status_code == 200
    s1_session = start1.json()
    session1_id = s1_session["session_id"]
    assert len(s1_session["questions"]) == 3
    assert "model_answer" not in s1_session["questions"][0]
    assert s1_session["remaining_seconds"] > 0

    # 5. Student 1 autosaves answer with XSS attempt -> sanitized & word count computed
    autosave_r = tc.put(
        f"/api/student/sessions/{session1_id}/autosave",
        json={
            "question_id": q_ids[0],
            "answer_text": "<script>alert('xss')</script>Sentence-BERT uses Siamese network pooling to produce sentence embeddings for cosine similarity.",
        },
        headers={"Authorization": f"Bearer {s1_tok}"},
    )
    assert autosave_r.status_code == 200
    assert autosave_r.json()["word_count"] >= 10

    # 6. Student 1 submits exam -> triggers background NLP evaluation
    submit_r = tc.post(
        f"/api/student/sessions/{session1_id}/submit",
        json={
            "answers": [
                {
                    "question_id": q_ids[1],
                    "answer_text": "Self-attention uses Query, Key, and Value matrices to process sequence context in parallel.",
                },
                {
                    "question_id": q_ids[2],
                    "answer_text": "Bcrypt applies salting to prevent brute-force cracking.",
                },
            ]
        },
        headers={"Authorization": f"Bearer {s1_tok}"},
    )
    assert submit_r.status_code == 200

    # Teacher inspects split-screen review
    review_r = tc.get(f"/api/teacher/sessions/{session1_id}/review", headers={"Authorization": f"Bearer {teacher_tok}"})
    assert review_r.status_code == 200
    review_data = review_r.json()
    assert review_data["is_graded"] is True
    assert review_data["total_ai_score"] > 15.0
    assert len(review_data["evaluations"]) == 3
    first_eval = review_data["evaluations"][0]
    assert "<script>" not in first_eval["student_answer"]

    # Teacher overrides score on Q1 and adds feedback -> audit log & auto total recalculation
    override_r = tc.put(
        f"/api/teacher/evaluations/{first_eval['eval_id']}/override",
        json={"final_score": 9.5, "teacher_feedback": "Clear explanation!", "reason": "Full conceptual clarity"},
        headers={"Authorization": f"Bearer {teacher_tok}"},
    )
    assert override_r.status_code == 200
    assert override_r.json()["teacher_override"] is True
    assert override_r.json()["final_score"] == 9.5

    with TestingSessionLocal() as db:
        audits = db.query(OverrideAuditLog).filter(OverrideAuditLog.eval_id == first_eval["eval_id"]).all()
        assert len(audits) == 1
        assert audits[0].new_score == 9.5

    # Teacher publishes results -> Student 1 downloads scorecard
    tc.post(f"/api/teacher/exams/{exam_id}/publish-results", headers={"Authorization": f"Bearer {teacher_tok}"})
    sc_r = tc.get(f"/api/student/sessions/{session1_id}/scorecard", headers={"Authorization": f"Bearer {s1_tok}"})
    assert sc_r.status_code == 200
    sc = sc_r.json()
    assert sc["total_max_marks"] == 25.0
    assert sc["total_final_score"] > 15.0
    assert len(sc["items"]) == 3

    # 7. Student 2 receives 3 warnings first, then 4th violation auto-submits & grades
    start2 = tc.post(f"/api/student/exams/{exam_id}/start", headers={"Authorization": f"Bearer {s2_tok}"})
    session2_id = start2.json()["session_id"]

    for expected_warn, ev_type in [(1, "copy_attempt"), (2, "paste_attempt"), (3, "tab_switch")]:
        w_resp = tc.post(
            f"/api/student/sessions/{session2_id}/cheating-event",
            json={"event_type": ev_type, "details": f"Warning {expected_warn}"},
            headers={"Authorization": f"Bearer {s2_tok}"},
        )
        assert w_resp.status_code == 200
        w_data = w_resp.json()
        assert w_data["auto_stopped"] is False
        assert w_data["warning_count"] == expected_warn
        assert w_data["session_status"] == "in_progress"

    cheat_r = tc.post(
        f"/api/student/sessions/{session2_id}/cheating-event",
        json={
            "event_type": "window_blur",
            "details": "Switched focus to another window",
            "answers": [
                {
                    "question_id": q_ids[0],
                    "answer_text": "Sentence-BERT uses Siamese network pooling.",
                }
            ],
        },
        headers={"Authorization": f"Bearer {s2_tok}"},
    )
    assert cheat_r.status_code == 200
    assert cheat_r.json()["auto_stopped"] is True
    assert cheat_r.json()["warning_count"] == 4
    assert cheat_r.json()["session_status"] == "auto_stopped_cheating"

    # Verify unsaved answer was auto-submitted & evaluated
    rev2 = tc.get(f"/api/teacher/sessions/{session2_id}/review", headers={"Authorization": f"Bearer {teacher_tok}"})
    assert rev2.status_code == 200
    assert rev2.json()["is_graded"] is True
    assert rev2.json()["total_ai_score"] > 0.0

    # Subsequent autosave is blocked (403 Forbidden)
    blocked_save = tc.put(
        f"/api/student/sessions/{session2_id}/autosave",
        json={"question_id": q_ids[0], "answer_text": "Trying to type after stop"},
        headers={"Authorization": f"Bearer {s2_tok}"},
    )
    assert blocked_save.status_code == 403

    # 8. HOD Read-Only Dashboard & Write-Blocking Verification
    hod_overview = tc.get("/api/hod/overview", headers={"Authorization": f"Bearer {hod_tok}"})
    assert hod_overview.status_code == 200
    ov = hod_overview.json()
    assert ov["auto_stopped_cheating_sessions"] == 1
    assert ov["total_cheating_events"] == 4

    hod_results = tc.get("/api/hod/results", headers={"Authorization": f"Bearer {hod_tok}"})
    assert hod_results.status_code == 200
    assert len(hod_results.json()) == 2

    hod_logs = tc.get("/api/hod/cheating-logs", headers={"Authorization": f"Bearer {hod_tok}"})
    assert hod_logs.status_code == 200
    assert len(hod_logs.json()) == 4
    assert any(log["event_type"] == "window_blur" and log["auto_stopped"] is True for log in hod_logs.json())

    # HOD cannot create exams or override grades (strictly read-only!)
    hod_write = tc.post(
        "/api/teacher/exams",
        json={
            "title": "Unauthorized Exam",
            "duration_minutes": 30,
            "schedule_start": now.isoformat(),
            "schedule_end": (now + timedelta(hours=1)).isoformat(),
        },
        headers={"Authorization": f"Bearer {hod_tok}"},
    )
    assert hod_write.status_code == 403


def test_frontend_static_routes(client):
    tc, _ = client
    idx = tc.get("/")
    assert idx.status_code == 200
    assert "AI Paperless Subjective Exam System" in idx.text

    css = tc.get("/static/styles.css")
    assert css.status_code == 200

    js = tc.get("/static/app.js")
    assert js.status_code == 200
