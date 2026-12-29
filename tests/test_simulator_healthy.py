"""gh-158: with no fault set, a simulated plant is healthy. Equipment runs, and
every reading stays inside the normal range topology.yaml gives it."""

import random
from pathlib import Path

import pytest

import instances

ROOT = Path(__file__).parent.parent
HALF_A_DAY = 6 * 60 * 60  # ticks, at 2 seconds each


@pytest.mark.parametrize("plant", ["", "-wtp2"])
def test_a_plant_without_faults_stays_normal(monkeypatch, plant):
    monkeypatch.setenv("TOPOLOGY_FILE", str(ROOT / f"topology{plant}.yaml"))
    monkeypatch.setenv("SIMULATOR_CONFIG_FILE", str(ROOT / f"simulator{plant}.yaml"))
    topology = instances._load_topology()
    types = {t.id: t for t in topology.equipment_types}
    normal = {
        (unit.name, attr.name): attr.normal_range
        for unit in topology.equipment_instances
        for attr in types[unit.type_id].attributes
    }

    random.seed(158)
    units = instances._build_instances()
    wrong = set()
    for _ in range(HALF_A_DAY):
        for _, unit, signals in units:
            for name, signal in signals.items():
                value = signal.next()
                limits = normal[unit, name]
                if limits is None:
                    ok = value is True
                else:
                    ok = limits.min <= value <= limits.max
                if not ok:
                    wrong.add(f"{unit}.{name}")
    assert sorted(wrong) == []
