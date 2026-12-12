-- ============================================================================
-- AI Paperless Subjective Examination System - PostgreSQL Relational Schema
-- Matches SRS Section 8.4, 11.5, 16 & System Architecture (Student, Teacher, HOD, Admin)
-- ============================================================================

CREATE TYPE user_role AS ENUM ('student', 'teacher', 'hod', 'admin');
CREATE TYPE session_status AS ENUM (
    'in_progress',
    'submitted',
    'auto_stopped_cheating',
    'timed_out'
);
CREATE TYPE cheating_event_type AS ENUM (
    'tab_switch',
    'window_blur',
    'visibility_hidden',
    'copy_attempt',
    'paste_attempt',
    'cut_attempt',
    'right_click',
    'before_unload'
);

-- 1. Users (Students, Teachers, HOD, Admins)
CREATE TABLE users (
    user_id         SERIAL PRIMARY KEY,
    username        VARCHAR(80) NOT NULL UNIQUE,
    full_name       VARCHAR(150) NOT NULL,
    roll_number     VARCHAR(40) UNIQUE,
    email           VARCHAR(150) UNIQUE,
    password_hash   VARCHAR(255) NOT NULL,
    role            user_role NOT NULL,
    department      VARCHAR(120) DEFAULT 'Computer Engineering',
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_users_role ON users(role);
CREATE INDEX idx_users_full_name ON users(full_name);

-- 2. Courses & Enrollments
CREATE TABLE courses (
    course_id       SERIAL PRIMARY KEY,
    code            VARCHAR(30) NOT NULL UNIQUE,
    name            VARCHAR(150) NOT NULL,
    department      VARCHAR(120) NOT NULL DEFAULT 'Computer Engineering',
    teacher_id      INTEGER NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE course_enrollments (
    enrollment_id   SERIAL PRIMARY KEY,
    course_id       INTEGER NOT NULL REFERENCES courses(course_id) ON DELETE CASCADE,
    student_id      INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    enrolled_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (course_id, student_id)
);

-- 3. Examinations
CREATE TABLE examinations (
    exam_id                 SERIAL PRIMARY KEY,
    course_id               INTEGER REFERENCES courses(course_id) ON DELETE SET NULL,
    title                   VARCHAR(200) NOT NULL,
    description             TEXT,
    created_by              INTEGER NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
    duration_minutes        INTEGER NOT NULL CHECK (duration_minutes > 0),
    schedule_start          TIMESTAMPTZ NOT NULL,
    schedule_end            TIMESTAMPTZ NOT NULL,
    autosave_interval_sec   INTEGER NOT NULL DEFAULT 20 CHECK (autosave_interval_sec BETWEEN 10 AND 60),
    shuffle_questions       BOOLEAN NOT NULL DEFAULT TRUE,
    is_published            BOOLEAN NOT NULL DEFAULT FALSE,
    results_published       BOOLEAN NOT NULL DEFAULT FALSE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (schedule_end > schedule_start)
);

CREATE INDEX idx_examinations_created_by ON examinations(created_by);

-- 4. Questions (with Model Answers & Mandatory Keywords)
CREATE TABLE questions (
    question_id     SERIAL PRIMARY KEY,
    exam_id         INTEGER NOT NULL REFERENCES examinations(exam_id) ON DELETE CASCADE,
    question_text   TEXT NOT NULL,
    max_marks       DOUBLE PRECISION NOT NULL CHECK (max_marks > 0),
    model_answer    TEXT NOT NULL,
    keywords        JSONB NOT NULL DEFAULT '[]'::jsonb,
    semantic_weight DOUBLE PRECISION NOT NULL DEFAULT 0.70 CHECK (semantic_weight >= 0 AND semantic_weight <= 1),
    keyword_weight  DOUBLE PRECISION NOT NULL DEFAULT 0.30 CHECK (keyword_weight >= 0 AND keyword_weight <= 1),
    order_index     INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX idx_questions_exam_id ON questions(exam_id);

-- 5. Exam Sessions (Per-student shuffled order, timer, status, total marks)
CREATE TABLE exam_sessions (
    session_id          SERIAL PRIMARY KEY,
    exam_id             INTEGER NOT NULL REFERENCES examinations(exam_id) ON DELETE CASCADE,
    student_id          INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    question_order      JSONB NOT NULL DEFAULT '[]'::jsonb,
    status              session_status NOT NULL DEFAULT 'in_progress',
    started_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at          TIMESTAMPTZ NOT NULL,
    submitted_at        TIMESTAMPTZ,
    stop_reason         VARCHAR(255),
    warning_count       INTEGER NOT NULL DEFAULT 0,
    total_ai_score      DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    total_final_score   DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    is_graded           BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (exam_id, student_id)
);

CREATE INDEX idx_exam_sessions_exam_student ON exam_sessions(exam_id, student_id);

-- 6. Student Responses (Autosave + Final Submission)
CREATE TABLE student_responses (
    response_id         SERIAL PRIMARY KEY,
    session_id          INTEGER NOT NULL REFERENCES exam_sessions(session_id) ON DELETE CASCADE,
    question_id         INTEGER NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    student_id          INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    answer_text         TEXT NOT NULL DEFAULT '',
    word_count          INTEGER NOT NULL DEFAULT 0,
    last_autosaved_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    submitted_at        TIMESTAMPTZ,
    is_final            BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (session_id, question_id)
);

CREATE INDEX idx_student_responses_session ON student_responses(session_id);

-- 7. Evaluation Results (AI NLP Score + Keyword Highlights + Teacher Override)
CREATE TABLE evaluation_results (
    eval_id             SERIAL PRIMARY KEY,
    response_id         INTEGER NOT NULL UNIQUE REFERENCES student_responses(response_id) ON DELETE CASCADE,
    semantic_score      DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    keyword_score       DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    matched_keywords    JSONB NOT NULL DEFAULT '[]'::jsonb,
    missing_keywords    JSONB NOT NULL DEFAULT '[]'::jsonb,
    highlighted_spans   JSONB NOT NULL DEFAULT '[]'::jsonb,
    ai_suggested_score  DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    final_score         DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    teacher_override    BOOLEAN NOT NULL DEFAULT FALSE,
    teacher_feedback    TEXT,
    reviewed_by         INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
    reviewed_at         TIMESTAMPTZ,
    evaluated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 8. Teacher Override Audit Logs (SRS Section 16 Acceptance Criteria)
CREATE TABLE override_audit_logs (
    audit_id        SERIAL PRIMARY KEY,
    eval_id         INTEGER NOT NULL REFERENCES evaluation_results(eval_id) ON DELETE CASCADE,
    teacher_id      INTEGER NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
    previous_score  DOUBLE PRECISION NOT NULL,
    new_score       DOUBLE PRECISION NOT NULL,
    reason          TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 9. Cheating Logs (Tab-switch, visibility change, copy/paste/cut, beforeunload)
CREATE TABLE cheating_logs (
    log_id          SERIAL PRIMARY KEY,
    session_id      INTEGER NOT NULL REFERENCES exam_sessions(session_id) ON DELETE CASCADE,
    student_id      INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    exam_id         INTEGER NOT NULL REFERENCES examinations(exam_id) ON DELETE CASCADE,
    event_type      cheating_event_type NOT NULL,
    details         TEXT,
    auto_stopped    BOOLEAN NOT NULL DEFAULT FALSE,
    detected_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_cheating_logs_exam ON cheating_logs(exam_id);
CREATE INDEX idx_cheating_logs_student ON cheating_logs(student_id);
