"""Unit tests for FastAPI receiver pipeline endpoints."""

from starlette.testclient import TestClient

from web_app.app import app

client = TestClient(app)


def test_api_list_preprocessors():
    resp = client.get("/api/receivers/preprocessors")
    assert resp.status_code == 200
    data = resp.json()
    assert "preprocessors" in data
    assert "active" in data
    ids = [p["id"] for p in data["preprocessors"]]
    assert "standard_scaler" in ids
    assert "minmax_scaler" in ids


def test_api_list_decoders():
    resp = client.get("/api/receivers/decoders")
    assert resp.status_code == 200
    data = resp.json()
    assert "decoders" in data
    assert "active" in data
    ids = [d["id"] for d in data["decoders"]]
    assert "none" in ids


def test_api_switch_preprocessor():
    resp = client.post("/api/receivers/preprocessor", json={"id": "minmax_scaler"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["active"]["id"] == "minmax_scaler"

    # Reset back to standard_scaler
    resp = client.post("/api/receivers/preprocessor", json={"id": "standard_scaler"})
    assert resp.status_code == 200


def test_api_switch_decoder():
    resp = client.post("/api/receivers/decoder", json={"id": "none"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["active"]["id"] == "none"


def test_api_receiver_status():
    resp = client.get("/api/receivers/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "preprocessor" in data
    assert "decoder" in data

