def _task(client):
    pid = client.post("/api/v1/projects", json={"name": "P"}).json()["id"]
    return client.post("/api/v1/tasks", json={"project_id": pid, "title": "T"}).json()["id"]


def test_post_and_list_message(client):
    tid = _task(client)
    resp = client.post(
        f"/api/v1/tasks/{tid}/messages",
        json={"content": "please analyze my RNA-seq data"},
    )
    assert resp.status_code == 201
    assert resp.json()["role"] == "user"
    assert resp.json()["message_type"] == "text"

    lst = client.get(f"/api/v1/tasks/{tid}/messages")
    assert lst.status_code == 200
    assert len(lst.json()) == 1


def test_message_bad_task_404(client):
    resp = client.post("/api/v1/tasks/nope/messages", json={"content": "x"})
    assert resp.status_code == 404
