"""
Turns a raw syllabus (PDF bytes or plain text) into structured assignments
and exam dates, for the cases where Canvas doesn't already have this
(a professor who only ever posted a PDF, for example).
"""
import json
import pdfplumber
import io
from anthropic import Anthropic

EXTRACTION_SYSTEM_PROMPT = """You read a college course syllabus and extract every gradable \
item into structured JSON. Be conservative: only include items with an actual date stated \
or clearly inferable (e.g. "Week 3 Friday" is not enough on its own, but "Feb 14" or \
"Friday, Feb 14" is). Today's academic term context, if given, can help resolve weekday-only \
references -- otherwise omit the date rather than guess.

Respond with ONLY a JSON object, no prose, no markdown fences, in this exact shape:
{
  "items": [
    {
      "name": "Midterm Exam",
      "date": "2026-10-14",   // ISO 8601 date, or null if not determinable
      "kind": "exam",          // one of: assignment, exam, quiz, project, reading, other
      "points_possible": 100,  // number or null
      "notes": "Covers chapters 1-6"
    }
  ],
  "policies": {
    "late_policy": "short summary or null",
    "grading_breakdown": "short summary or null"
  }
}"""


def extract_text_from_pdf(file_bytes: bytes) -> str:
    text_parts = []
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            text_parts.append(page_text)
    return "\n".join(text_parts)


def parse_syllabus_text(syllabus_text: str, api_key: str, model: str = "claude-sonnet-5") -> dict:
    client = Anthropic(api_key=api_key)
    response = client.messages.create(
        model=model,
        max_tokens=4000,
        system=EXTRACTION_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": syllabus_text[:100_000]}],
    )
    raw = "".join(block.text for block in response.content if block.type == "text").strip()
    # Model was told not to use fences, but strip them defensively if present.
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw.split("\n", 1)[1] if "\n" in raw else raw
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"Could not parse AI syllabus extraction as JSON: {e}\nRaw: {raw[:500]}")
