def _make_project(client):
    return client.post("/api/v1/projects", json={"name": "P"}).json()["id"]


def test_create_task(client):
    pid = _make_project(client)
    resp = client.post("/api/v1/tasks", json={"project_id": pid, "title": "DE analysis"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["state"] == "created"
    assert body["project_id"] == pid


def test_get_task(client):
    pid = _make_project(client)
    tid = client.post("/api/v1/tasks", json={"project_id": pid, "title": "T"}).json()["id"]
    got = client.get(f"/api/v1/tasks/{tid}")
    assert got.status_code == 200
    assert got.json()["title"] == "T"


def test_task_bad_project_404(client):
    resp = client.post("/api/v1/tasks", json={"project_id": "missing", "title": "T"})
    assert resp.status_code == 404
