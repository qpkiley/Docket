"""
Thin SQLite layer. No ORM -- this is a small single-user app, so plain
sqlite3 with a couple of helper functions is easier to read and debug
than pulling in SQLAlchemy.
"""
import sqlite3
import json
from pathlib import Path
from contextlib import contextmanager

DB_PATH = Path(__file__).parent / "campus.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canvas_id TEXT UNIQUE,
    name TEXT NOT NULL,
    code TEXT,
    term TEXT,
    color TEXT DEFAULT '#3B5BA5',
    syllabus_body TEXT,
    syllabus_source TEXT DEFAULT 'canvas',
    custom_label INTEGER DEFAULT 0  -- 1 once the user renames it; sync then leaves name/code alone
);

CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canvas_id TEXT UNIQUE,
    course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    due_at TEXT,
    points_possible REAL,
    kind TEXT DEFAULT 'assignment',
    description TEXT,
    html_url TEXT,
    source TEXT DEFAULT 'canvas'
);

CREATE TABLE IF NOT EXISTS schedule_blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    day_of_week INTEGER NOT NULL,   -- 0=Monday .. 6=Sunday
    start_time TEXT NOT NULL,       -- "14:00"
    end_time TEXT NOT NULL,         -- "15:15"
    location TEXT
);

CREATE TABLE IF NOT EXISTS sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    synced_at TEXT NOT NULL,
    note TEXT
);
"""


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA)


def upsert_course(conn, canvas_id, name, code, term, syllabus_body=None, color=None):
    row = conn.execute("SELECT id, color, custom_label FROM courses WHERE canvas_id = ?", (canvas_id,)).fetchone()
    if row:
        if row["custom_label"]:
            # User renamed this course -- a re-sync shouldn't stomp that
            # back to whatever Canvas/the feed calls it.
            conn.execute(
                "UPDATE courses SET term=?, syllabus_body=COALESCE(?, syllabus_body) WHERE id=?",
                (term, syllabus_body, row["id"]),
            )
        else:
            conn.execute(
                "UPDATE courses SET name=?, code=?, term=?, syllabus_body=COALESCE(?, syllabus_body) WHERE id=?",
                (name, code, term, syllabus_body, row["id"]),
            )
        return row["id"]
    cur = conn.execute(
        "INSERT INTO courses (canvas_id, name, code, term, syllabus_body, color) VALUES (?, ?, ?, ?, ?, ?)",
        (canvas_id, name, code, term, syllabus_body, color or _pick_color(conn)),
    )
    return cur.lastrowid


def upsert_assignment(conn, canvas_id, course_id, name, due_at, points_possible, kind, description, html_url, source="canvas"):
    if canvas_id is not None:
        row = conn.execute("SELECT id FROM assignments WHERE canvas_id = ?", (canvas_id,)).fetchone()
        if row:
            conn.execute(
                """UPDATE assignments SET name=?, due_at=?, points_possible=?, kind=?, description=?, html_url=?
                   WHERE id=?""",
                (name, due_at, points_possible, kind, description, html_url, row["id"]),
            )
            return row["id"]
    cur = conn.execute(
        """INSERT INTO assignments (canvas_id, course_id, name, due_at, points_possible, kind, description, html_url, source)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (canvas_id, course_id, name, due_at, points_possible, kind, description, html_url, source),
    )
    return cur.lastrowid


_PALETTE = ["#3B5BA5", "#B0562B", "#5B8266", "#7A4FA0", "#C1442E", "#2C7A73", "#A0752C"]


def _pick_color(conn):
    n = conn.execute("SELECT COUNT(*) AS c FROM courses").fetchone()["c"]
    return _PALETTE[n % len(_PALETTE)]


def rename_course(conn, course_id, name=None, code=None):
    if name is not None:
        conn.execute("UPDATE courses SET name = ?, custom_label = 1 WHERE id = ?", (name, course_id))
    if code is not None:
        conn.execute("UPDATE courses SET code = ?, custom_label = 1 WHERE id = ?", (code, course_id))


def all_courses(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM courses ORDER BY name").fetchall()]


def all_assignments(conn, course_id=None):
    if course_id:
        rows = conn.execute(
            "SELECT * FROM assignments WHERE course_id = ? ORDER BY due_at IS NULL, due_at", (course_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM assignments ORDER BY due_at IS NULL, due_at").fetchall()
    return [dict(r) for r in rows]


def all_schedule_blocks(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM schedule_blocks").fetchall()]


def add_schedule_block(conn, course_id, day_of_week, start_time, end_time, location):
    cur = conn.execute(
        "INSERT INTO schedule_blocks (course_id, day_of_week, start_time, end_time, location) VALUES (?, ?, ?, ?, ?)",
        (course_id, day_of_week, start_time, end_time, location),
    )
    return cur.lastrowid


def log_sync(conn, note=""):
    from datetime import datetime, timezone
    conn.execute("INSERT INTO sync_log (synced_at, note) VALUES (?, ?)", (datetime.now(timezone.utc).isoformat(), note))


def snapshot_for_ai(conn):
    """Everything the AI needs to answer questions, as plain JSON-able dicts."""
    return {
        "courses": all_courses(conn),
        "assignments": all_assignments(conn),
        "schedule_blocks": all_schedule_blocks(conn),
    }
