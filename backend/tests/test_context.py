def test_context_empty_for_new_task(client):
    pid = client.post("/api/v1/projects", json={"name": "P"}).json()["id"]
    tid = client.post("/api/v1/tasks", json={"project_id": pid, "title": "T"}).json()["id"]
    resp = client.get(f"/api/v1/tasks/{tid}/context")
    assert resp.status_code == 200
    assert resp.json() == []


def test_context_bad_task_404(client):
    assert client.get("/api/v1/tasks/nope/context").status_code == 404
