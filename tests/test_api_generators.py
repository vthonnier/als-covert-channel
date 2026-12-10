"""Unit tests for FastAPI generator API endpoints."""

from starlette.testclient import TestClient

from web_app.app import app

client = TestClient(app)


def test_api_list_generators():
    resp = client.get("/api/generators")
    assert resp.status_code == 200
    gen_ids = [g["id"] for g in resp.json()["generators"]]
    assert "beacon_video" in gen_ids


def test_api_generator_not_found():
    resp = client.get("/api/generators/non_existent_gen/export-gif?code=1010")
    assert resp.status_code == 404
