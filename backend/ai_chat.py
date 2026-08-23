"""
The Q&A layer. For a single semester's worth of data, the whole unified
dataset comfortably fits in the context window, so we just hand it all
to Claude as system context on every turn rather than standing up a
vector store -- simpler, and nothing here needs semantic search.
"""
import json
from datetime import datetime
from anthropic import Anthropic

SYSTEM_TEMPLATE = """You are the assistant inside a student's personal course dashboard. \
You answer questions about their classes, assignments, exams, and weekly schedule using \
ONLY the data provided below -- don't invent dates, grades, or policies that aren't in it.

Today's date is {today}.

Here is the student's current course data, as JSON:
{data}

Guidelines:
- Give direct, specific answers ("Your Bio 201 midterm is Thursday Oct 9 at 2pm"), not vague summaries.
- When asked what's due "this week" or "soon", compute relative to today's date above.
- If something isn't in the data (e.g. a grade that hasn't been entered, a policy the \
syllabus didn't specify), say so plainly instead of guessing.
- Keep answers conversational and short unless the student asks for a full rundown."""


def answer_question(question: str, snapshot: dict, history: list[dict], api_key: str, model: str = "claude-sonnet-5") -> str:
    client = Anthropic(api_key=api_key)
    system = SYSTEM_TEMPLATE.format(
        today=datetime.now().strftime("%A, %B %d, %Y"),
        data=json.dumps(snapshot, indent=2, default=str),
    )
    messages = history + [{"role": "user", "content": question}]
    response = client.messages.create(
        model=model,
        max_tokens=1024,
        system=system,
        messages=messages,
    )
    return "".join(block.text for block in response.content if block.type == "text").strip()
