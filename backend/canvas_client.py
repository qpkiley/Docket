"""
Minimal wrapper around the Canvas LMS REST API.

Canvas's API is plain REST + a personal access token, so this is just
`requests` with pagination handling. Docs: https://canvas.instructure.com/doc/api/

You'll need:
  CANVAS_BASE_URL   e.g. https://yourschool.instructure.com
  CANVAS_TOKEN      generated at Account > Settings > + New Access Token
"""
import requests


class CanvasClient:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}"})

    def _get_paginated(self, path: str, params: dict | None = None):
        """Canvas paginates via a Link header -- follow 'next' until it's gone."""
        url = f"{self.base_url}/api/v1{path}"
        results = []
        while url:
            resp = self.session.get(url, params=params, timeout=30)
            resp.raise_for_status()
            results.extend(resp.json())
            params = None  # only needed on the first request; 'next' url already has them
            url = resp.links.get("next", {}).get("url")
        return results

    def list_active_courses(self):
        """Active enrollments for the current term, including syllabus body."""
        return self._get_paginated(
            "/courses",
            params={
                "enrollment_state": "active",
                "include[]": ["syllabus_body", "term"],
                "per_page": 100,
            },
        )

    def list_assignments(self, course_id: int):
        return self._get_paginated(
            f"/courses/{course_id}/assignments",
            params={"per_page": 100, "order_by": "due_at"},
        )

    def list_calendar_events(self, course_ids: list[int], event_type: str = "event"):
        """event_type is 'event' or 'assignment'. Exams are often posted as calendar events."""
        context_codes = [f"course_{cid}" for cid in course_ids]
        params = {
            "type": event_type,
            "per_page": 100,
            "all_events": "true",
        }
        # Canvas expects repeated context_codes[] params; requests handles list values for that.
        params["context_codes[]"] = context_codes
        return self._get_paginated("/calendar_events", params=params)

    def whoami(self):
        resp = self.session.get(f"{self.base_url}/api/v1/users/self", timeout=15)
        resp.raise_for_status()
        return resp.json()
