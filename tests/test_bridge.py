"""Unit tests for ALS stream bridge status and device detection."""

import pytest

from web_app.bridge import ALSStreamBridge


@pytest.mark.anyio
async def test_bridge_status_and_device_check():
    bridge = ALSStreamBridge(default_source="mock")
    # Verify mock source initialization
    stats = bridge.get_stats()
    assert stats["source"] == "mock"
    assert stats["preprocessor"] == "standard_scaler"

    # Test status broadcast
    received = []

    async with bridge.subscribe() as q:
        bridge._broadcast_status("info")
        item = await q.get()
        received.append(item)

    assert len(received) == 1
    assert received[0]["type"] == "status"
    assert "status" in received[0]["data"]
    assert received[0]["data"]["level"] == "info"

    # Test adb check returns a tuple (bool, str)
    ok, msg = await bridge._check_adb_device()
    assert isinstance(ok, bool)
    assert isinstance(msg, str)


@pytest.mark.anyio
async def test_bridge_preprocessor_recomputes_history_and_broadcasts():
    bridge = ALSStreamBridge(default_source="mock")
    bridge.record_sample(10.0, 20.0, 10000)
    bridge.record_sample(11.0, 60.0, 11000)
    bridge.record_sample(12.0, 40.0, 12000)

    async with bridge.subscribe() as q:
        bridge.set_preprocessor("minmax_scaler")
        sync_msg = await q.get()

    assert sync_msg["type"] == "history_sync"
    assert sync_msg["preprocessor"] == "minmax_scaler"
    assert len(sync_msg["history"]) == 3
    assert [pt["processed"] for pt in sync_msg["history"]] == [0.5, 1.0, 0.5]

    bridge.set_preprocessor("passthrough")
    assert [pt["processed"] for pt in bridge.get_history_snapshot()] == [
        20.0,
        60.0,
        40.0,
    ]
