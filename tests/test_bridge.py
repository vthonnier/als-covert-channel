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
