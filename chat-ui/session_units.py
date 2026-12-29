"""Which units a session examined, and which it found a problem on (gh-146).

The two lists of the incident record (spec Part III, v0.9), as topology.yaml
IDs. A unit is examined when a call returned a reading or some history of it.
A call that failed or found nothing doesn't count, and neither does a unit that
was only named. The plant snapshot chat-ui puts in every single-agent prompt
isn't a call, so it doesn't count either: it would list every unit every time.
"""

import json
import re
from collections.abc import Iterable

_READINGS = ("mqtt__", "opcua__")
# These answer in rows. A row usually names its unit, but a query can drop that
# column; then the units the query names are the ones it read.
_QUERIES = {"influxdb__query", "memory__run_correlation"}
_HISTORY = "memory__get_equipment_history"
_TAG_KEYS = ("tag_id", "topic", "node_id")
_VALUE_KEYS = ("value", "last_value")


class SessionUnits:
    """Use one per session, shared by its specialists."""

    def __init__(self, topology):
        units = topology.equipment_instances
        self._order = [u.id for u in units]
        self._id_of = {key.lower(): u.id for u in units for key in (u.id, u.name)}
        self._unit_of_tag: dict[str, set[str]] = {}
        for unit in units:
            for binding in unit.tag_bindings.values():
                self._unit_of_tag.setdefault(binding.tag_id, set()).add(unit.id)
        keys = sorted(map(re.escape, self._id_of), key=len, reverse=True)
        self._named = re.compile(rf"(?<!\w)(?:{'|'.join(keys)})(?!\w)", re.I)
        self._examined: set[str] = set()
        self._affected: set[str] = set()

    @property
    def examined(self) -> list[str]:
        """Every unit the session read, and every affected one."""
        found = self._examined | self._affected
        return [u for u in self._order if u in found]

    @property
    def affected(self) -> list[str]:
        return [u for u in self._order if u in self._affected]

    def see(self, tool: str, args: dict, result: str) -> None:
        """Take in one tool call and what it returned."""
        if result.startswith("Error"):
            return
        if tool.startswith(_READINGS):
            for tag in _tags_read(_json(result)):
                self._examined |= self._unit_of_tag.get(tag) or self._in(tag)
        elif tool in _QUERIES:
            if result.strip() not in ("", "[]", "No results."):
                self._examined |= self._in(result) or self._in(_text(args))
        elif tool == _HISTORY:
            # The text of an incident names other units too, so go by the call.
            history = _json(result)
            if isinstance(history, dict) and any(
                isinstance(v, list) and v for v in history.values()
            ):
                self._examined |= self._in(_text(args))

    def affect(self, finding: dict | None) -> None:
        """Take in a parsed verdict: the units of a FINDINGS block that isn't
        Normal. A name this plant doesn't have is left out."""
        if (
            finding
            and finding["kind"] == "findings"
            and finding["status"] != "Normal"
            and finding["units"]
        ):
            self.affect_units(finding["units"])

    def affect_units(self, units: Iterable[str]) -> None:
        self._affected |= {
            self._id_of[u.lower()] for u in units if u.lower() in self._id_of
        }

    def _in(self, text: str) -> set[str]:
        return {self._id_of[m.lower()] for m in self._named.findall(text)}


def _json(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return None


def _text(args: dict) -> str:
    return "\n".join(v for v in args.values() if isinstance(v, str))


def _tags_read(node) -> list[str]:
    """The tags that come with a value, at any depth: a single reading, a scan,
    a history, or a tree that was asked for values."""
    if isinstance(node, list):
        return [t for item in node for t in _tags_read(item)]
    if not isinstance(node, dict):
        return []
    tags = [t for v in node.values() for t in _tags_read(v)]
    if any(node.get(k) is not None for k in _VALUE_KEYS):
        tags += [node[k] for k in _TAG_KEYS if isinstance(node.get(k), str)][:1]
    return tags
