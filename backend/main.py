import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

import database as db
from canvas_client import CanvasClient
from canvas_feed_client import fetch_feed_events
from syllabus_parser import extract_text_from_pdf, parse_syllabus_text
import ai_chat

load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CANVAS_BASE_URL = os.getenv("CANVAS_BASE_URL", "")
CANVAS_TOKEN = os.getenv("CANVAS_TOKEN", "")
CANVAS_FEED_URL = os.getenv("CANVAS_FEED_URL", "")
CHAT_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5")

# REST API needs a token; the calendar feed needs neither a token nor the
# base URL (the feed URL is already fully self-contained). Prefer the API
# when both happen to be configured, since it carries more detail
# (points, syllabus body) than the feed does.
CANVAS_METHOD = "api" if (CANVAS_BASE_URL and CANVAS_TOKEN) else ("feed" if CANVAS_FEED_URL else None)

app = FastAPI(title="Campus Copilot")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

db.init_db()


# ---------- schemas ----------

class ChatRequest(BaseModel):
    message: str
    history: list[dict] = []


class ScheduleBlockRequest(BaseModel):
    course_id: int
    day_of_week: int
    start_time: str
    end_time: str
    location: Optional[str] = None


class CourseUpdateRequest(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None


# ---------- routes ----------

@app.get("/api/health")
def health():
    return {
        "ok": True,
        "canvas_configured": CANVAS_METHOD is not None,
        "canvas_method": CANVAS_METHOD,
        "anthropic_configured": bool(ANTHROPIC_API_KEY),
    }


@app.post("/api/canvas/sync")
def sync_canvas():
    if CANVAS_METHOD == "api":
        return _sync_via_api()
    if CANVAS_METHOD == "feed":
        return _sync_via_feed()
    raise HTTPException(
        400,
        "Set either (CANVAS_BASE_URL + CANVAS_TOKEN) or CANVAS_FEED_URL in backend/.env first. "
        "If your school blocks student API tokens, use CANVAS_FEED_URL -- see the README.",
    )


def _sync_via_api():
    client = CanvasClient(CANVAS_BASE_URL, CANVAS_TOKEN)
    try:
        courses = client.list_active_courses()
    except Exception as e:
        raise HTTPException(502, f"Canvas request failed: {e}")

    added_assignments = 0
    with db.get_conn() as conn:
        for c in courses:
            course_id = db.upsert_course(
                conn,
                canvas_id=str(c["id"]),
                name=c.get("name", "Untitled course"),
                code=c.get("course_code"),
                term=(c.get("term") or {}).get("name"),
                syllabus_body=c.get("syllabus_body"),
            )
            try:
                assignments = client.list_assignments(c["id"])
            except Exception:
                assignments = []
            for a in assignments:
                db.upsert_assignment(
                    conn,
                    canvas_id=str(a["id"]),
                    course_id=course_id,
                    name=a.get("name", "Untitled assignment"),
                    due_at=a.get("due_at"),
                    points_possible=a.get("points_possible"),
                    kind="exam" if "exam" in (a.get("name") or "").lower() else "assignment",
                    description=None,  # Canvas returns HTML here; skip storing raw HTML
                    html_url=a.get("html_url"),
                )
                added_assignments += 1
        db.log_sync(conn, note=f"api sync: {len(courses)} courses, {added_assignments} assignments")

    return {"courses_synced": len(courses), "assignments_synced": added_assignments, "method": "api"}


def _sync_via_feed():
    try:
        events = fetch_feed_events(CANVAS_FEED_URL)
    except Exception as e:
        raise HTTPException(502, f"Couldn't read the calendar feed: {e}")

    added = 0
    with db.get_conn() as conn:
        course_row_ids = {}
        for ev in events:
            key = ev["course_key"]
            if key not in course_row_ids:
                course_row_ids[key] = db.upsert_course(
                    conn,
                    canvas_id=f"feed:{key}",
                    name=ev["course_label"],
                    code=ev["course_label"],
                    term=None,
                )
            db.upsert_assignment(
                conn,
                canvas_id=f"feed:{ev['uid']}",
                course_id=course_row_ids[key],
                name=ev["title"],
                due_at=ev["due_at"],
                points_possible=None,
                kind=ev["kind"],
                description=None,
                html_url=ev["url"],
                source="canvas_feed",
            )
            added += 1
        db.log_sync(conn, note=f"feed sync: {len(course_row_ids)} courses, {added} events")

    return {"courses_synced": len(course_row_ids), "assignments_synced": added, "method": "feed"}


@app.get("/api/courses")
def get_courses():
    with db.get_conn() as conn:
        return db.all_courses(conn)


@app.patch("/api/courses/{course_id}")
def update_course(course_id: int, body: CourseUpdateRequest):
    with db.get_conn() as conn:
        exists = conn.execute("SELECT 1 FROM courses WHERE id = ?", (course_id,)).fetchone()
        if not exists:
            raise HTTPException(404, f"No course with id {course_id}.")
        db.rename_course(conn, course_id, name=body.name, code=body.code)
    return {"ok": True}


@app.get("/api/assignments")
def get_assignments(course_id: Optional[int] = None):
    with db.get_conn() as conn:
        return db.all_assignments(conn, course_id)


@app.post("/api/schedule")
def add_schedule_block(body: ScheduleBlockRequest):
    with db.get_conn() as conn:
        exists = conn.execute("SELECT 1 FROM courses WHERE id = ?", (body.course_id,)).fetchone()
        if not exists:
            raise HTTPException(404, f"No course with id {body.course_id}. Sync Canvas or add the course first.")
        block_id = db.add_schedule_block(
            conn, body.course_id, body.day_of_week, body.start_time, body.end_time, body.location
        )
    return {"id": block_id}


@app.get("/api/schedule")
def get_schedule():
    with db.get_conn() as conn:
        return db.all_schedule_blocks(conn)


@app.post("/api/syllabus/upload")
async def upload_syllabus(course_id: int = Form(...), file: UploadFile = File(...)):
    if not ANTHROPIC_API_KEY:
        raise HTTPException(400, "Set ANTHROPIC_API_KEY in backend/.env first.")

    file_bytes = await file.read()
    if file.filename.lower().endswith(".pdf"):
        text = extract_text_from_pdf(file_bytes)
    else:
        text = file_bytes.decode("utf-8", errors="ignore")

    if not text.strip():
        raise HTTPException(422, "Couldn't extract any text from that file.")

    try:
        parsed = parse_syllabus_text(text, ANTHROPIC_API_KEY, model=CHAT_MODEL)
    except Exception as e:
        raise HTTPException(502, f"Syllabus parsing failed: {e}")

    added = 0
    with db.get_conn() as conn:
        conn.execute(
            "UPDATE courses SET syllabus_body = ?, syllabus_source = 'upload' WHERE id = ?",
            (text[:50_000], course_id),
        )
        for item in parsed.get("items", []):
            db.upsert_assignment(
                conn,
                canvas_id=None,
                course_id=course_id,
                name=item.get("name", "Untitled item"),
                due_at=item.get("date"),
                points_possible=item.get("points_possible"),
                kind=item.get("kind", "assignment"),
                description=item.get("notes"),
                html_url=None,
                source="syllabus_upload",
            )
            added += 1

    return {"items_added": added, "policies": parsed.get("policies", {})}


@app.post("/api/chat")
def chat(body: ChatRequest):
    if not ANTHROPIC_API_KEY:
        raise HTTPException(400, "Set ANTHROPIC_API_KEY in backend/.env first.")
    with db.get_conn() as conn:
        snapshot = db.snapshot_for_ai(conn)
    try:
        reply = ai_chat.answer_question(body.message, snapshot, body.history, ANTHROPIC_API_KEY, model=CHAT_MODEL)
    except Exception as e:
        raise HTTPException(502, f"Chat request failed: {e}")
    return {"reply": reply}


# ---------- serve the frontend ----------

FRONTEND_DIR = Path(__file__).parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

    @app.get("/")
    def index():
        return FileResponse(FRONTEND_DIR / "index.html")
