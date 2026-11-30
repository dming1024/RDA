def test_create_and_get_project(client):
    resp = client.post("/api/v1/projects", json={"name": "GSE297974"})
    assert resp.status_code == 201
    pid = resp.json()["id"]

    got = client.get(f"/api/v1/projects/{pid}")
    assert got.status_code == 200
    assert got.json()["name"] == "GSE297974"


def test_list_projects(client):
    client.post("/api/v1/projects", json={"name": "A"})
    client.post("/api/v1/projects", json={"name": "B"})
    resp = client.get("/api/v1/projects")
    assert resp.status_code == 200
    assert {p["name"] for p in resp.json()} == {"A", "B"}


def test_get_missing_project_404(client):
    assert client.get("/api/v1/projects/nope").status_code == 404
