"""Unit tests for FastAPI generator API endpoints."""

from starlette.testclient import TestClient

from web_app.app import app

client = TestClient(app)


def test_api_list_generators():
    resp = client.get("/api/generators")
    assert resp.status_code == 200
    data = resp.json()
    assert "generators" in data
    gen_ids = [g["id"] for g in data["generators"]]
    assert "binary_ook" in gen_ids
    assert "multilevel_pam" in gen_ids
    assert "rgbw_color" in gen_ids


def test_api_generate_code():
    resp = client.post("/api/generators/binary_ook/code", json={"length": 10})
    assert resp.status_code == 200
    data = resp.json()
    assert data["generator_id"] == "binary_ook"
    assert len(data["code"]) == 10
    assert all(c in "01" for c in data["code"])


def test_api_render_frames():
    resp = client.post(
        "/api/generators/binary_ook/render",
        json={"code": "10110", "fps": 5.0, "params": {"mode": "fullscreen"}},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["generator_id"] == "binary_ook"
    assert data["fps"] == 5.0
    assert data["frame_count"] > 0
    assert len(data["frames"]) == data["frame_count"]
    assert data["frames"][0]["data_url"].startswith("data:image/png;base64,")


def test_api_export_gif():
    resp = client.get("/api/generators/binary_ook/export-gif?code=1010&fps=5.0")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/gif"
    assert len(resp.content) > 0


def test_api_generator_not_found():
    resp = client.get("/api/generators/non_existent_gen/export-gif?code=1010")
    assert resp.status_code == 404

