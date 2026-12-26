"""The repair that links old incidents to the units they name (gh-137)."""

import importlib.util
import socket
from pathlib import Path

import pytest

pytest.importorskip("ladybug")

from fieldworks.memory import GraphClient, GraphConfig  # noqa: E402
from fieldworks.topology import load, seed_topology  # noqa: E402

root = Path(__file__).parent.parent
_spec = importlib.util.spec_from_file_location(
    "_link_incidents", root / "memory-mcp" / "link_incidents.py"
)
link_incidents = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(link_incidents)

INTAKE, DISTRIBUTION, TREATMENT = 2, 3, 5  # copies per diagnosis: units in the area


def _close(graph):
    graph._conn.close()
    graph._db.close()


def _save(graph, session, text, copies, status="fault_detected"):
    """What the old version saved: the same incident once per unit, no links."""
    for n in range(copies):
        graph.execute_write(
            "CREATE (:Incident {id: $id, session_id: $s, diagnosis: $d, status: $st, "
            "confidence: 0.9, timestamp: '2026-08-01T10:00:00', outcome: 'monitoring'})",
            {"id": f"{session}-{n}", "s": session, "d": text, "st": status},
        )


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "graph" / "fieldworks.db"
    graph = GraphClient(GraphConfig(db_path=path))
    seed_topology(load(root / "topology.yaml"), graph)
    _save(graph, "one", "RawWater_01 lost suction", INTAKE)
    _save(graph, "two", "HighService_01 and FinishedWater_01", DISTRIBUTION)
    _save(graph, "none", "The broker is offline", TREATMENT)
    _save(graph, "elsewhere", "RawWater_01 starves the clarifier", TREATMENT)
    _save(graph, "nothing", "RawWater_01", INTAKE, "unable_to_determine")
    _save(graph, "odd", "RawWater_01", 4)
    _save(graph, "old", "UV_01", TREATMENT, "**anomaly_detected**_(escalating)")
    _close(graph)
    return path


def _read(path):
    graph = GraphClient(GraphConfig(db_path=path))
    links = graph.query_graph(
        "MATCH (i:Incident)-[:INCIDENT_ON]->(e:Equipment) "
        "RETURN i.session_id AS s, e.name AS unit ORDER BY s, unit"
    )
    nodes = graph.query_graph("MATCH (i:Incident) RETURN i.* ORDER BY i.id")
    _close(graph)
    return [(r["s"], r["unit"]) for r in links], nodes


def _files(path):
    return {f.name: f.read_bytes() for f in path.parent.iterdir() if f.is_file()}


LINKS = [
    ("old", "UV_01"),
    ("one", "RawWater_01"),
    ("two", "FinishedWater_01"),
    ("two", "HighService_01"),
]


def test_links_each_named_unit_and_changes_no_incident(db, capsys):
    before = _read(db)[1]
    assert link_incidents.main(["--db", str(db), "--apply"]) == 0
    links, after = _read(db)
    assert links == LINKS
    assert after == before
    out = capsys.readouterr().out
    assert "odd" in out  # four copies fit no area


def test_the_preview_writes_nothing(db, capsys):
    before = _files(db)
    assert link_incidents.main(["--db", str(db)]) == 0
    assert _files(db) == before
    assert "4 to link" in capsys.readouterr().out


def test_a_second_run_adds_nothing(db, capsys):
    link_incidents.main(["--db", str(db), "--apply"])
    capsys.readouterr()
    assert link_incidents.main(["--db", str(db), "--apply"]) == 0
    assert _read(db)[0] == LINKS
    assert "0 to link" in capsys.readouterr().out
    assert len(list(db.parent.glob("before-link-*"))) == 1


def test_it_keeps_a_copy_from_before(db):
    link_incidents.main(["--db", str(db), "--apply"])
    [copy] = db.parent.glob("before-link-*")
    assert _read(copy / db.name)[0] == []


def test_it_refuses_while_memory_mcp_runs(db, monkeypatch, capsys):
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setenv("MEMORY_MCP_PORT", str(server.getsockname()[1]))
        assert link_incidents.main(["--db", str(db), "--apply"]) == 1
    assert _read(db)[0] == []
    assert "stop" in capsys.readouterr().err.lower()


def test_a_wrong_path_is_an_error_not_a_new_graph(tmp_path):
    missing = tmp_path / "nope.db"
    assert link_incidents.main(["--db", str(missing)]) == 1
    assert not missing.exists()
