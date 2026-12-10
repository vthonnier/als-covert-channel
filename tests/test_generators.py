"""Unit tests for the generator registry."""

from generators.registry import get_registry


def test_registry_discovery():
    ids = [g.id for g in get_registry().list_all()]
    assert "beacon_video" in ids
