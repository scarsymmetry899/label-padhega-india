"""FastAPI route smoke tests for all P8 Demo UI screens."""

from __future__ import annotations

from fastapi.testclient import TestClient

from web.app import _load_active_tasks, create_app


def test_all_demo_ui_screens_return_200() -> None:
    client = TestClient(create_app())

    for route in ("/", "/merit", "/factory", "/proof", "/review"):
        resp = client.get(route)
        assert resp.status_code == 200, f"Route {route} returned {resp.status_code}"

    exam_filtered = client.get("/?family=food_label&difficulty=1")
    assert exam_filtered.status_code == 200

    tasks, _ = _load_active_tasks()
    assert tasks, "Expected packaged or generated tasks to be available"
    task_resp = client.get(f"/task/{tasks[0].id}")
    assert task_resp.status_code == 200
    assert "ORACLE GROUND TRUTH" in task_resp.text
