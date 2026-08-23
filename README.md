# Docket

A small self-hosted app that pulls your courses, assignments, and exam dates
from Canvas, lets you fill gaps with an uploaded syllabus PDF, and puts an
AI chat panel on top that can answer questions like *"what's due this
week"* or *"what's the late policy for Chem 202"* using only your own data.

Everything runs locally on your machine. Your Canvas token and Anthropic
API key live in a `.env` file that never leaves your computer.

## What it does

- **Syncs Canvas** — pulls your active courses, assignments, and due dates
  either via the Canvas REST API (personal access token) or via your
  Canvas calendar feed URL, for schools that block student tokens.
- **Reads syllabus PDFs** — for courses where the real syllabus is only a
  PDF, upload it and Claude extracts assignments, exam dates, point values,
  and policies into the same dashboard.
- **One dashboard** — every course's deadlines merged into a single agenda,
  grouped into Overdue / Today / This week / Later. Double-click a course
  chip to give it a friendlier name than whatever Canvas calls it — that
  rename sticks even after future syncs.
- **Chat, scoped to your data** — the AI only answers from what's actually
  in your synced courses and syllabi; it won't invent a due date or a grade.

## Setup

**1. Install dependencies**

```bash
cd backend
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

**2. Get your credentials**

Docket can access your Canvas in two ways. Some schools prohibit external use of Canvas personal access tokens; if this applies to you, please use Option B. Otherwise, use Option A.

- **Option A — personal access token** (richer data: points possible,
  full syllabus text). Canvas → Account → Settings → scroll to "Approved
  Integrations" → **+ New Access Token**. Copy it immediately; Canvas
  only shows it once. Also grab your **Canvas base URL**, e.g.
  `https://yourschool.instructure.com`.
- **Option B — calendar feed URL** (works even when your school blocks
  student tokens — **this is the one to use at UF**, and at any other
  school where "New Access Token" isn't available to students). In
  Canvas: click **Calendar** in the left nav → the **Calendar Feed**
  link near the bottom-right of the sidebar → copy the URL it shows you.
  It'll look like `https://ufl.instructure.com/feeds/calendars/user_XXXX.ics`.
  Treat that URL like a password — anyone who has it can read your
  assignment due dates, since the long ID in it *is* the authentication.
  This option gives you titles and due dates only, no points or syllabus
  text, so lean on the syllabus PDF upload to fill those in per course.
- **Anthropic API key** (needed either way): create one at
  [console.anthropic.com](https://console.anthropic.com) under API Keys.
  This is a pay-as-you-go key — a semester of chatting and syllabus
  parsing is typically a few dollars, but check current pricing in the
  [Claude API docs](https://docs.claude.com) before relying on an estimate.

**3. Configure**

```bash
cp .env.example .env
# then edit .env: fill in EITHER the token+base-url pair OR the feed URL,
# plus your Anthropic key
```

**4. Run it**

```bash
uvicorn main:app --reload
```

Open **http://127.0.0.1:8000** — click **Sync Canvas**, and your dashboard
populates. Use **Upload syllabus** for any course where Canvas doesn't
already have the dates.

## How the AI answering works

On each chat message, the backend hands Claude your full current course
list, assignment list, and schedule as structured context (small enough
for one semester to fit comfortably), along with today's date, and asks
it to answer using only that data. There's no separate vector database —
for a single semester's worth of courses, that would be more machinery
than the problem needs.

## Notes and limits

- **Read-only by design.** This never writes anything back to Canvas.
- **Canvas due dates aren't always the full picture.** Some instructors
  don't keep Canvas assignment dates current — that's what the syllabus
  upload feature is for, as a cross-check.
- **Class meeting times** (lecture/section times, as opposed to
  assignment due dates) often live in your school's registration system
  rather than Canvas. There's a `POST /api/schedule` endpoint to add
  those manually; a UI for it is a natural next addition if you want it.
- **Single user, local only.** There's no login system — it assumes it's
  running on your own machine for your own courses. Don't deploy this
  publicly without adding auth first.

## Project layout

```
backend/
  main.py                FastAPI app and routes
  canvas_client.py       Canvas REST API wrapper (personal access token)
  canvas_feed_client.py  Canvas calendar feed (.ics) parser (no token needed)
  syllabus_parser.py     PDF text extraction + AI structured extraction
  ai_chat.py             Chat endpoint's Claude call
  database.py            SQLite schema and queries
frontend/
  index.html / style.css / app.js   Dashboard + chat UI (no build step)
```
