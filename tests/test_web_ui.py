"""FastAPI route smoke tests for all P8 Demo UI screens."""

from __future__ import annotations

from fastapi.testclient import TestClient

from web.app import create_app


def test_all_demo_ui_screens_return_200() -> None:
    client = TestClient(create_app())

    for route in ("/", "/merit", "/factory", "/proof", "/review"):
        resp = client.get(route)
        assert resp.status_code == 200, f"Route {route} returned {resp.status_code}"

    # Verify Exam Paper filtering works and Task Detail loads on first packaged/generated task
    exam_filtered = client.get("/?family=food_label&difficulty=1")
    assert exam_filtered.status_code == 200

    task_resp = client.get("/task/lpi-food-42-0000")
    assert task_resp.status_code == 200
    assert "ORACLE GROUND TRUTH" in task_resp.text
