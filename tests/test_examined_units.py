"""Which units a session examined and which were affected (gh-146)."""

import asyncio
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

import claude_loop
import multi_agent_loop
import session_store
from session_units import SessionUnits
from topology import load

import test_follow_ups as loops

_scratch = loops._scratch  # a scratch metrics.db, and no real tools

PUMP, UV = "raw_water_pump_1", "uv_1"
FLOW = "Plant/WTP/Pump/RawWater_01/Flow"
LAMP = "Plant/WTP/UV/UV_01/Intensity"


@pytest.fixture
def units():
    return SessionUnits(load())


def _scan(*topics):
    return json.dumps(
        {
            "entries": [
                {"topic": t, "last_value": 1.5, "quality": "good"} for t in topics
            ]
        }
    )


# ── examined ─────────────────────────────────────────────────────────────────


def test_a_scan_of_the_plant_lists_every_unit_it_returned(units):
    topology = load()
    tags = [
        b.tag_id for u in topology.equipment_instances for b in u.tag_bindings.values()
    ]
    units.see("mqtt__scan", {"topic_pattern": "#"}, _scan(*tags))
    assert units.examined == [u.id for u in topology.equipment_instances]


@pytest.mark.parametrize(
    "tool, args, result, expected",
    [
        (
            "mqtt__read_tag",
            {"tag_id": FLOW},
            json.dumps({"tag_id": FLOW, "value": 100.9, "quality": "good"}),
            [PUMP],
        ),
        # A value of 0 or false is a reading.
        ("mqtt__read_tag", {}, json.dumps({"tag_id": FLOW, "value": 0}), [PUMP]),
        (
            "mqtt__get_topic_tree",
            {"include_values": True},
            json.dumps({"Plant": {"UV_01": {"tag_id": LAMP, "value": 87}}}),
            [UV],
        ),
        # OPC-UA: its node IDs aren't the topology's topics, but name the unit.
        (
            "opcua__read_tag_history",
            {"tag_id": "ns=2;s=UV_01.Intensity"},
            json.dumps({"values": [{"tag_id": "ns=2;s=UV_01.Intensity", "value": 1}]}),
            [UV],
        ),
        # The rows say which units were read, whatever the query names.
        (
            "influxdb__query",
            {"flux_query": 'r.instance == "RawWater_01" or r.instance == "UV_01"'},
            "1 record(s):\n  time=x  value=3  instance=UV_01",
            [UV],
        ),
        # The rows don't name a unit, so the query says it.
        (
            "influxdb__query",
            {"flux_query": 'r.instance == "RawWater_01" |> group()'},
            "1 record(s):\n  time=x  value=3",
            [PUMP],
        ),
        (
            "memory__run_correlation",
            {"sql": "SELECT instance, avg(value) FROM wtp_process"},
            json.dumps([{"instance": "UV_01", "avg": 3}]),
            [UV],
        ),
        # An incident's text names other units as well.
        (
            "memory__get_equipment_history",
            {"equipment_id": "RawWater_01"},
            json.dumps({"incidents": [{"diagnosis": "UV_01 is healthy"}]}),
            [PUMP],
        ),
    ],
)
def test_a_reading_call_counts(units, tool, args, result, expected):
    units.see(tool, args, result)
    assert units.examined == expected
    assert units.affected == []


@pytest.mark.parametrize(
    "tool, args, result",
    [
        ("mqtt__read_tag", {"tag_id": FLOW}, "Error calling mqtt__read_tag: timeout"),
        ("mqtt__scan", {"topic_pattern": FLOW}, _scan()),
        ("mqtt__read_tag", {}, json.dumps({"tag_id": FLOW, "value": None})),
        ("mqtt__get_topic_tree", {}, json.dumps({"UV_01": {"tag_id": LAMP}})),
        ("mqtt__discover_tags", {}, json.dumps({"tags": [{"tag_id": LAMP}]})),
        ("mqtt__scan", {}, _scan("Plant/WTP/Events/FaultInjected")),
        ("influxdb__query", {"flux_query": "RawWater_01"}, "No results."),
        ("memory__run_correlation", {"sql": "'RawWater_01'"}, "[]"),
        (
            "memory__get_equipment_history",
            {"equipment_id": "RawWater_01"},
            json.dumps({"equipment_id": "RawWater_01", "incidents": []}),
        ),
        ("audit__query_by_equipment", {"equipment_id": "UV_01"}, '{"sessions": [1]}'),
        ("control__propose_action", {"target": "UV_01"}, "Action denied"),
        ("memory__query_knowledge", {"query": "UV_01"}, '[{"text": "UV_01 manual"}]'),
    ],
)
def test_a_call_that_read_nothing_does_not(units, tool, args, result):
    units.see(tool, args, result)
    assert units.examined == []


def test_a_longer_name_is_not_taken_for_a_shorter_one():
    def unit(name):
        return SimpleNamespace(id=name.lower(), name=name, tag_bindings={})

    found = SessionUnits(
        SimpleNamespace(equipment_instances=[unit("Pump_1"), unit("Pump_10")])
    )
    found.see("influxdb__query", {}, "1 record(s): instance=Pump_10")
    assert found.examined == ["pump_10"]


# ── affected ─────────────────────────────────────────────────────────────────


def _finding(status="Fault Detected", units=("UV_01",), kind="findings"):
    return {"kind": kind, "status": status, "units": units and list(units)}


def test_affected_units_are_ids_once_each_and_count_as_examined(units):
    units.affect(_finding(units=("UV_01", "uv_1", "RAWWATER_01", "the lamp")))
    units.affect(_finding("Anomaly Detected"))
    assert units.affected == units.examined == [PUMP, UV]


@pytest.mark.parametrize(
    "finding",
    [
        None,
        _finding("Normal"),
        _finding(units=None),
        _finding(units=()),
        {"kind": "summary", "status": "Fault Detected", "units": None},
    ],
)
def test_other_verdicts_affect_nothing(units, finding):
    units.affect(finding)
    assert units.affected == []


# ── what is stored ───────────────────────────────────────────────────────────


def _answer(status="Fault Detected", line="Affected units: UV_01\n"):
    return f"FINDINGS:\nStatus: {status}\nConfidence: 0.9\n{line}Key observations:\n- x"


@pytest.mark.parametrize("mode", ["single", "multi"])
@pytest.mark.parametrize(
    "answer, affected",
    [(_answer(), UV), (_answer("Normal"), None), (_answer(line=""), None)],
    ids=["fault", "normal", "no line"],
)
def test_the_summary_has_the_affected_units(monkeypatch, mode, answer, affected):
    loops._run(monkeypatch, mode, loops.FIRST, answer)
    (row,) = session_store.get_session_summaries()
    assert row["affected_units"] == affected
    assert row["equipment"] == (affected or "")


def test_specialists_findings_add_up(monkeypatch):
    """Two specialists with a problem each; Cascade names neither unit."""
    named = {"intake": ["RawWater_01"], "treatment": ["UV_01"]}

    async def specialist(config, *args, **kwargs):
        queue, session = args[5], args[6]
        session.see("mqtt__scan", {}, _scan("Plant/WTP/UV/UV_02/Intensity"))
        session.affect_units(named.get(config["name"], []))
        await queue.put(None)

    monkeypatch.setattr(multi_agent_loop, "_run_specialist", specialist)
    summary = "SUMMARY:\nStatus: Fault Detected\nOverview: Two faults."
    loops._run(monkeypatch, "multi", loops.FIRST, summary)
    (row,) = session_store.get_session_summaries()
    assert row["affected_units"] == f"{PUMP},{UV}"
    assert row["equipment"] == f"{PUMP},{UV},uv_2"


def test_an_old_database_gets_the_column_and_keeps_its_rows(monkeypatch, tmp_path):
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as c, c:
        c.execute("""CREATE TABLE session_summaries (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,
                session_id TEXT NOT NULL UNIQUE, user_question TEXT, equipment TEXT,
                diagnosis TEXT, status TEXT, confidence REAL, mode TEXT,
                site_id TEXT NOT NULL DEFAULT 'wtp')""")
        c.execute(
            "INSERT INTO session_summaries (ts, session_id, equipment, status) "
            "VALUES ('2026-08-01', 'old', 'RawWater_01', 'Fault Detected')"
        )
        before = c.execute("SELECT * FROM session_summaries").fetchone()
    monkeypatch.setattr(session_store, "_DB_PATH", str(path))
    session_store._init_db()
    session_store._init_db()
    with closing(sqlite3.connect(path)) as c:
        after = c.execute("SELECT * FROM session_summaries").fetchone()
    assert after == (*before, None)
