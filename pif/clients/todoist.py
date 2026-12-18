"""Todoist: create tasks and read projects/tasks. No completing, deleting or editing anything of yours."""

from __future__ import annotations

import httpx

from pif.config import env

BASE = "https://api.todoist.com/api/v1"
PROJECT_NAME = "Pay It Forward"


class Todoist:
    def __init__(self, token: str | None = None, client: httpx.Client | None = None):
        self._c = client or httpx.Client(
            base_url=BASE, timeout=20.0,
            headers={"Authorization": f"Bearer {token or env('TODOIST_API_TOKEN')}"},
        )

    @staticmethod
    def _items(data):
        return data.get("results", []) if isinstance(data, dict) else data

    def _get_all(self, path: str) -> list[dict]:
        out, cursor = [], None
        for _ in range(20):
            r = self._c.get(path, params={"cursor": cursor} if cursor else None)
            r.raise_for_status()
            data = r.json()
            out += self._items(data)
            cursor = data.get("next_cursor") if isinstance(data, dict) else None
            if not cursor:
                break
        return out

    def find_project(self, name: str = PROJECT_NAME) -> str | None:
        for p in self._get_all("/projects"):
            if p.get("name") == name:
                return p["id"]
        return None

    def create_project(self, name: str = PROJECT_NAME) -> str:
        r = self._c.post("/projects", json={"name": name})
        r.raise_for_status()
        return r.json()["id"]

    def create_task(self, content: str, description: str, project_id: str, due_string: str = "today") -> dict:
        r = self._c.post("/tasks", json={"content": content, "description": description,
                                         "project_id": project_id, "due_string": due_string})
        r.raise_for_status()
        return r.json()

    @staticmethod
    def task_url(task_id: str) -> str:
        return f"https://app.todoist.com/app/task/{task_id}"
