import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.languages import language_status
from app.main import app

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
client = TestClient(app)


def wait_job(job_id: str, timeout: float = 120) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.1)
    raise AssertionError("job timeout")


def create_example(number: int) -> int:
    data = json.loads((EXAMPLES / "tasks" / f"{number:02d}.json").read_text(encoding="utf-8"))
    data.pop("number")
    res = client.post("/api/tasks", json=data)
    assert res.status_code == 201, res.text
    return res.json()["id"]


@pytest.fixture(scope="module")
def tasks():
    ids = {}
    for number in range(1, 7):
        task_id = create_example(number)
        job = wait_job(client.post(f"/api/tasks/{task_id}/tests/generate", json={"count": 60}).json()["job_id"])
        assert job["status"] == "done", job["error"]
        assert [s["status"] for s in job["stages"]] == ["done"] * 6
        ids[number] = task_id
    return ids


@pytest.mark.parametrize("number", range(1, 7))
def test_full_practice_pipeline(tasks, number):
    task_id = tasks[number]
    task = client.get(f"/api/tasks/{task_id}").json()
    assert task["tests_status"] == "ready" and task["tests_count"] > 0
    flowchart = json.loads((EXAMPLES / "schemas" / f"{number:02d}.json").read_text(encoding="utf-8"))

    check = client.post("/api/practice/check", json={"task_id": task_id, "flowchart": flowchart}).json()
    assert check["status"] == "checked", check["report"]["issues"]
    attempt = check["attempt_id"]

    pseudo = client.post(f"/api/practice/attempts/{attempt}/pseudocode", json={}).json()
    assert pseudo["status"] == "pseudocode" and pseudo["pseudocode"].startswith("начало")

    for lang in ("python", "cpp"):
        if not language_status(lang)[0]:
            continue
        tr = client.post(f"/api/practice/attempts/{attempt}/translate", json={"language": lang}).json()
        assert tr["status"] == "translated", tr["translation_meta"]["compile_output"]
        job = wait_job(client.post(f"/api/practice/attempts/{attempt}/run", json={}).json()["job_id"])
        assert job["status"] == "done", job["error"]
        report = job["result"]
        assert report["percent"] == 100.0, [(r["verdict"], r["message"]) for r in report["results"] if r["verdict"] != "OK"][:3]
        assert report["max_memory_kb"] > 0
    assert client.get(f"/api/practice/attempts/{attempt}").json()["status"] == "tested"


def test_steps_are_gated(tasks):
    task_id = tasks[1]
    broken = {"nodes": [{"id": "s", "type": "start", "label": "Начало"}], "edges": []}
    check = client.post("/api/practice/check", json={"task_id": task_id, "flowchart": broken}).json()
    assert check["status"] == "checked_failed"
    attempt = check["attempt_id"]
    res = client.post(f"/api/practice/attempts/{attempt}/pseudocode", json={})
    assert res.status_code == 409
    assert res.json()["detail"]["required_step"] == "checked"
    assert client.post(f"/api/practice/attempts/{attempt}/translate", json={"language": "python"}).status_code == 409
    assert client.post(f"/api/practice/attempts/{attempt}/run", json={}).status_code == 409


def test_wrong_algorithm_fails_tests(tasks):
    task_id = tasks[1]
    flowchart = json.loads((EXAMPLES / "schemas" / "01.json").read_text(encoding="utf-8"))
    for node in flowchart["nodes"]:
        if node["id"] == "d":
            node["label"] = "a < b?"  # outputs the minimum instead of the maximum
    attempt = client.post("/api/practice/check", json={"task_id": task_id, "flowchart": flowchart}).json()["attempt_id"]
    client.post(f"/api/practice/attempts/{attempt}/pseudocode", json={})
    client.post(f"/api/practice/attempts/{attempt}/translate", json={"language": "python"})
    job = wait_job(client.post(f"/api/practice/attempts/{attempt}/run", json={}).json()["job_id"])
    assert job["result"]["verdict"] == "WA"
    assert job["result"]["percent"] < 100


def test_modules_and_compare_endpoints(tasks):
    modules = client.get("/api/modules").json()["modules"]
    assert len(modules) == 6
    sample = client.get("/api/modules/schema_validator/sample-input", params={"task_id": tasks[2]}).json()
    job = wait_job(client.post("/api/modules/schema_validator/compare", json={
        "input": sample, "variants": [{"engine": "algorithm"}, {"engine": "networkx"}]}).json()["job_id"])
    assert job["status"] == "done"
    assert job["result"]["summary"]["verdicts_consistent"] is True


def test_task_crud_and_spec_validation():
    bad = client.post("/api/tasks", json={"title": "x", "statement": "y", "reference_code": "print(1)",
                                          "input_spec": "a: wrong"})
    assert bad.status_code == 422
    assert client.post("/api/spec/validate", json={"spec": "n: int [1..5]"}).json()["ok"]
    task = client.post("/api/tasks", json={"title": "x", "statement": "y", "reference_code": "print(int(input())*2)",
                                           "input_spec": "n: int [1..5]"}).json()
    added = client.post(f"/api/tasks/{task['id']}/tests", json={"input": "4"}).json()
    assert added["expected"] == "8\n"
    upd = client.put(f"/api/tasks/{task['id']}", json={"reference_code": "print(int(input())*3)"}).json()
    assert upd["tests_status"] == "outdated"
    assert client.delete(f"/api/tasks/{task['id']}").status_code == 204


def test_providers_crud():
    presets = client.get("/api/ai/presets").json()
    assert {"gigachat", "openrouter", "kilo", "ovh", "ollama"} <= {p["id"] for p in presets}
    res = client.post("/api/ai/providers", json={"preset": "gigachat"})
    assert res.status_code == 422  # key required
    created = client.post("/api/ai/providers", json={"preset": "ollama", "base_url": "http://127.0.0.1:9/v1"}).json()
    assert created["is_default"] is True
    test = client.post(f"/api/ai/providers/{created['id']}/test").json()
    assert test["ok"] is False and test["error"]
    assert client.delete(f"/api/ai/providers/{created['id']}").status_code == 204


def test_admin_token_protects_teacher_actions(monkeypatch, tasks):
    from app.config import settings

    monkeypatch.setattr(settings, "admin_token", "s3cret")
    body = {"title": "x", "statement": "y", "reference_code": "print(1)"}
    assert client.post("/api/tasks", json=body).status_code == 401
    assert client.post("/api/ai/providers", json={"preset": "ollama"}).status_code == 401
    assert client.post("/api/modules/code_runner/run", json={"input": {}}).status_code == 401
    ok = client.post("/api/tasks", json=body, headers={"Authorization": "Bearer s3cret"})
    assert ok.status_code == 201
    assert client.get("/api/auth/status", headers={"X-Admin-Token": "s3cret"}).json()["admin"] is True
    # practice stays open
    flowchart = json.loads((EXAMPLES / "schemas" / "01.json").read_text(encoding="utf-8"))
    assert client.post("/api/practice/check", json={"task_id": tasks[1], "flowchart": flowchart}).status_code == 200
    client.delete(f"/api/tasks/{ok.json()['id']}", headers={"Authorization": "Bearer s3cret"})


def test_practice_ai_engines_can_be_disabled(monkeypatch, tasks):
    from app.config import settings

    monkeypatch.setattr(settings, "practice_ai_engines", False)
    flowchart = json.loads((EXAMPLES / "schemas" / "01.json").read_text(encoding="utf-8"))
    res = client.post("/api/practice/check", json={"task_id": tasks[1], "flowchart": flowchart, "engine": "llm"})
    assert res.status_code == 403
    res = client.post("/api/practice/check", json={"task_id": tasks[1], "flowchart": flowchart, "engine": "algorithm"})
    assert res.status_code == 200


def test_practice_ai_code_translation_can_be_disabled(monkeypatch, tasks):
    from app.config import settings

    monkeypatch.setattr(settings, "practice_ai_code", False)
    flowchart = json.loads((EXAMPLES / "schemas" / "01.json").read_text(encoding="utf-8"))
    attempt = client.post("/api/practice/check", json={"task_id": tasks[1], "flowchart": flowchart}).json()["attempt_id"]
    client.post(f"/api/practice/attempts/{attempt}/pseudocode", json={})
    res = client.post(f"/api/practice/attempts/{attempt}/translate", json={"language": "python", "engine": "llm"})
    assert res.status_code == 403
    res = client.post(f"/api/practice/attempts/{attempt}/translate", json={"language": "python", "engine": "transpiler"})
    assert res.status_code == 200
    assert client.get("/api/auth/status").json()["practice_ai_code"] is False
