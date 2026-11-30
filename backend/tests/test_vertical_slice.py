def test_end_to_end_slice(client):
    project = client.post("/api/v1/projects", json={"name": "GSE297974"}).json()
    task = client.post(
        "/api/v1/tasks", json={"project_id": project["id"], "title": "DE"}
    ).json()
    client.post(
        f"/api/v1/tasks/{task['id']}/messages",
        json={"content": "compare WTKO and KQKO"},
    )
    msgs = client.get(f"/api/v1/tasks/{task['id']}/messages").json()
    ctx = client.get(f"/api/v1/tasks/{task['id']}/context").json()
    assert len(msgs) == 1
    assert ctx == []
    assert client.get(f"/api/v1/tasks/{task['id']}").json()["state"] == "created"
