"""Tag bindings match the topics this plant publishes (gh-130).

fieldworks-core matches readings to units by tag ID. A binding that doesn't
match gets no reading and no error, so a dead sensor would go unnoticed."""

import pytest

from instances import INSTANCES
from topology import load

from fieldworks.agents import LiveSignals


def _published(root):
    """Every topic simulator.py publishes process values to."""
    return {
        f"{root}/{type_}/{unit}/{attribute}"
        for type_, unit, attributes in INSTANCES
        for attribute in attributes
    }


def _bound(topology):
    return {
        binding.tag_id
        for unit in topology.equipment_instances
        for binding in unit.tag_bindings.values()
    }


@pytest.mark.parametrize("root", [None, "Plant/WTP", "Plant/WTP2", "Site/North/WTP"])
def test_every_binding_is_a_published_topic(monkeypatch, root):
    if root:
        monkeypatch.setenv("PLANT_TOPIC_ROOT", root)
    else:
        monkeypatch.delenv("PLANT_TOPIC_ROOT", raising=False)
    assert _bound(load()) == _published(root or "Plant/WTP")


def test_a_silent_unit_is_found_under_another_root(monkeypatch):
    monkeypatch.setenv("PLANT_TOPIC_ROOT", "Plant/WTP2")
    signals = LiveSignals(load())
    topic = "Plant/WTP2/Pump/RawWater_01/Flow"
    signals.see({"entries": [{"topic": topic, "quality": "uncertain", "stale": True}]})
    assert "RawWater_01: no live reading at all" in signals.specialist_note("intake")
