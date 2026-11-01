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
    from web_app.app import bridge

    bridge.clear()
    bridge.record_sample(1000.0, 10.0, 1000000)
    bridge.record_sample(1001.0, 30.0, 1001000)

    resp = client.post("/api/receivers/preprocessor", json={"id": "minmax_scaler"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["active"]["id"] == "minmax_scaler"
    assert len(data["history"]) == 2
    assert data["history"][-1]["processed"] == 1.0
    assert data["history"][-1]["preprocessor"] == "minmax_scaler"

    resp = client.post("/api/receivers/preprocessor", json={"id": "passthrough"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["active"]["id"] == "passthrough"
    assert data["history"][-1]["processed"] == 30.0

    # Reset back to standard_scaler
    resp = client.post("/api/receivers/preprocessor", json={"id": "standard_scaler"})
    assert resp.status_code == 200
    bridge.clear()


def test_static_assets_no_store_cache_headers():
    for path in ("/", "/js/app.js", "/js/chart_manager.js", "/css/style.css"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "no-store" in resp.headers.get("cache-control", "")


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
