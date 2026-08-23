"""
Alternative to canvas_client.py for schools that disable personal access
tokens for students (UF is one of them -- this is a Canvas admin setting,
not a UF-specific thing, so plenty of other schools do it too).

Canvas always exposes a per-user calendar feed regardless of that setting:
in Canvas, go to Calendar -> "Calendar Feed" link (bottom right of the
calendar sidebar) -> copy the URL. It looks like:

    https://<school>.instructure.com/feeds/calendars/user_XXXXXXXXXXXX.ics

The long token in the URL *is* the auth -- Canvas deliberately makes this
readable without OAuth so it can be pasted into Google/Apple/Outlook
calendars. Treat it like a password anyway: anyone with the URL can read
your assignment due dates.

Trade-off vs. the REST API: this only gives us what Canvas puts on the
calendar -- title, due date/time, and a link back to the assignment. No
points_possible, no submission type, no syllabus body. That's what the
syllabus PDF upload feature is for -- use it to fill in the gaps.
"""
import re
from datetime import datetime, date

import requests
from icalendar import Calendar

TRAILING_BRACKET = re.compile(r"^(.*?)\s*\[([^\[\]]+)\]\s*$")

# Canvas puts the course id in the URL in different shapes depending on
# whether the event is an assignment (/courses/123456/assignments/789)
# or a plain calendar event (?include_contexts=course_123456), so check
# both rather than assuming one URL shape.
COURSE_ID_PATTERNS = (
    re.compile(r"/courses/(\d+)"),
    re.compile(r"course_(\d+)"),
)


def _extract_course_id(url: str) -> str | None:
    for pattern in COURSE_ID_PATTERNS:
        m = pattern.search(url)
        if m:
            return m.group(1)
    return None
EXAM_KEYWORDS = ("exam", "midterm")
QUIZ_KEYWORDS = ("quiz",)


def fetch_feed_bytes(feed_url: str) -> bytes:
    # Canvas feed URLs are sometimes copied with a leading "webcal://" --
    # that's just "https://" for calendar apps that handle subscriptions
    # specially; plain HTTPS GET works fine for us.
    normalized = feed_url.replace("webcal://", "https://", 1)
    resp = requests.get(normalized, timeout=30)
    resp.raise_for_status()
    return resp.content


def parse_feed_bytes(raw: bytes) -> list[dict]:
    cal = Calendar.from_ical(raw)
    events = []
    for component in cal.walk("VEVENT"):
        summary = str(component.get("summary", "")).strip()
        if not summary:
            continue

        title, course_label = _split_summary(summary)
        url = str(component.get("url") or "")
        # Prefer the numeric course id embedded in the URL -- it's stable
        # and, unlike the bracketed label, the same for every event type
        # (assignment vs. plain calendar event) within one course, so it
        # won't accidentally split one course into two. Fall back to the
        # bracketed label, then to a catch-all bucket for personal events.
        course_key = _extract_course_id(url) or course_label or "personal"

        dtstart = component.get("dtstart")
        due_at = _to_iso(dtstart.dt) if dtstart else None

        uid = str(component.get("uid") or "") or f"{course_key}:{summary}:{due_at}"

        events.append({
            "uid": uid,
            "title": title,
            "course_key": course_key,
            "course_label": course_label or "Canvas",
            "due_at": due_at,
            "url": url or None,
            "kind": _guess_kind(title),
        })
    return events


def fetch_feed_events(feed_url: str) -> list[dict]:
    return parse_feed_bytes(fetch_feed_bytes(feed_url))


def _split_summary(summary: str):
    m = TRAILING_BRACKET.match(summary)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return summary, None


def _to_iso(value) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        # Date-only (no time component, e.g. an all-day due date) -- keep
        # it as a bare date so the frontend doesn't invent a fake midnight
        # time to display.
        return value.isoformat()
    return str(value)


def _guess_kind(title: str) -> str:
    low = title.lower()
    if any(k in low for k in EXAM_KEYWORDS):
        return "exam"
    if any(k in low for k in QUIZ_KEYWORDS):
        return "quiz"
    return "assignment"
