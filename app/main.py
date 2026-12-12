from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import settings
from app.database import Base, engine
from app.routers import admin, auth, hod, student, teacher

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def _ensure_sqlite_migrations() -> None:
    if not settings.DATABASE_URL.startswith("sqlite"):
        return
    with engine.begin() as conn:
        cols = [row[1] for row in conn.execute(text("PRAGMA table_info(exam_sessions)")).fetchall()]
        if cols and "warning_count" not in cols:
            conn.execute(text("ALTER TABLE exam_sessions ADD COLUMN warning_count INTEGER NOT NULL DEFAULT 0"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_migrations()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "Backend API and Database Layer for the AI Paperless Subjective Examination System "
        "(Authentication, Question Shuffling, Autosave, Anti-Cheating Auto-Stop, Decoupled NLP Grading, "
        "Teacher Manual Override + Audit Log, Digital Scorecards, and Read-Only HOD Oversight)."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(teacher.router)
app.include_router(student.router)
app.include_router(hod.router)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_frontend() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health", tags=["Health"])
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": settings.APP_NAME, "environment": settings.ENVIRONMENT}
