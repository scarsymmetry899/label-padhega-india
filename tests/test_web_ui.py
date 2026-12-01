"""End-to-end FastAPI route, filter, model-run, and factory tests for the Demo UI."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from web import app as web_app_module
from web.app import _load_active_tasks, create_app


def test_all_demo_ui_screens_and_filters_return_200() -> None:
    client = TestClient(create_app())

    for route in ("/", "/merit", "/factory", "/proof", "/review"):
        resp = client.get(route)
        assert resp.status_code == 200, f"Route {route} returned {resp.status_code}"

    # Filter combinations on Exam Paper
    for query in (
        "/?family=food_label&difficulty=1",
        "/?family=gst_bill",
        "/?family=prescription",
        "/?source=real",
        "/?perturbation=glare",
        "/?category=unanswerable",
    ):
        r = client.get(query)
        assert r.status_code == 200, f"Filter {query} returned {r.status_code}"

    tasks, _ = _load_active_tasks()
    assert tasks, "Expected packaged or generated tasks to be available"
    task_resp = client.get(f"/task/{tasks[0].id}")
    assert task_resp.status_code == 200
    assert "ORACLE GROUND TRUTH" in task_resp.text


def test_factory_generate_and_task_model_run_e2e(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tmp_gen = tmp_path / "gen"
    tmp_rep = tmp_path / "reports"
    monkeypatch.setattr(web_app_module, "GEN_DIR", tmp_gen)
    monkeypatch.setattr(web_app_module, "REPORTS_DIR", tmp_rep)

    client = TestClient(create_app())

    # 1. Trigger Factory "Paper banao" -> generates 4 oracle-verified tasks in tmp_gen
    gen_resp = client.post(
        "/factory/generate",
        data={"count": "4", "seed": "77"},
        follow_redirects=True,
    )
    assert gen_resp.status_code == 200
    assert "Generated 4 oracle-verified tasks" in gen_resp.text
    assert (tmp_gen / "tasks.jsonl").exists()

    # 2. Exam Paper picks up the newly generated tasks
    exam_resp = client.get("/")
    assert exam_resp.status_code == 200
    assert "lpi-food-77-0000" in exam_resp.text

    # 3. Run local rapidocr-baseline model on a task from the UI endpoint
    run_resp = client.post(
        "/task/lpi-food-77-0000/run",
        data={"model_id": "rapidocr-baseline"},
        follow_redirects=True,
    )
    assert run_resp.status_code == 200
    assert "rapidocr-baseline" in run_resp.text
    assert (tmp_rep / "model_results.jsonl").exists()
    assert (tmp_rep / "scores.jsonl").exists()
