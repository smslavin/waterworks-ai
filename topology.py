"""Shared topology.yaml loader for the waterworks-ai stack.

simulator/topology.py and chat-ui/topology.py are thin shims that re-export
this module. Edit here; both layers pick it up automatically.

Thin wrapper around fieldworks.topology.load() — env-var/default path
resolution is waterworks-ai's own concern, not the framework's.
"""

import os
from pathlib import Path

import yaml
from fieldworks.topology import TopologyConfig
from fieldworks.topology import load as _fw_load

_DEFAULT_PATH = Path(__file__).parent / "topology.yaml"


def _resolve_path(path: str | Path | None) -> Path:
    return Path(path) if path else Path(os.environ.get("TOPOLOGY_FILE", _DEFAULT_PATH))


def load(path: str | Path | None = None) -> TopologyConfig:
    topology = _fw_load(_resolve_path(path))
    root = os.environ.get("PLANT_TOPIC_ROOT")
    if root:
        _set_topic_root(topology, root)
    return topology


def _set_topic_root(topology: TopologyConfig, root: str) -> None:
    """Put this plant's topic root in every tag binding.

    Every plant loads the same topology.yaml, and one can publish under its own
    root. A binding that doesn't match the published topic gets no reading,
    with no error (gh-130). Topics are <root>/<Type>/<Instance>/<Attribute>.
    """
    for unit in topology.equipment_instances:
        for binding in unit.tag_bindings.values():
            binding.tag_id = "/".join([root, *binding.tag_id.split("/")[-3:]])


def load_extensions(path: str | Path | None = None) -> dict:
    """Raw top-level keys fieldworks.topology.load() doesn't know about
    (insight_categories) — waterworks-ai's own config sections,
    ignored (not rejected) by the fieldworks-core schema.
    """
    with open(_resolve_path(path)) as f:
        return yaml.safe_load(f)
