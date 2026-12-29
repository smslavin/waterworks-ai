"""audit-mcp's search by unit: old rows hold names, new ones IDs (gh-146)."""

import importlib.util
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import session_store

_spec = importlib.util.spec_from_file_location(
    "_audit_server", Path(__file__).parent.parent / "audit-mcp" / "server.py"
)

FAULT, NORMAL = "Fault Detected", "Normal"


@pytest.fixture
def audit(monkeypatch, tmp_path):
    db = str(tmp_path / "metrics.db")
    monkeypatch.setenv("METRICS_DB_PATH", db)
    monkeypatch.setattr(session_store, "_DB_PATH", db)
    session_store._init_db()
    server = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(server)
    rows = [
        ("old", "RawWater_01,UV_01", None, FAULT),
        ("old-normal", "RawWater_01", None, NORMAL),
        ("no-verdict", "RawWater_01", None, None),
        ("other", "uv_1", "uv_1", FAULT),
        ("near", "RawWater_010", None, FAULT),
        ("examined", "raw_water_pump_1,uv_1", "uv_1", FAULT),
        ("affected", "raw_water_pump_1,uv_1", "raw_water_pump_1", FAULT),
    ]
    start = datetime.now(timezone.utc) - timedelta(hours=1)
    with closing(sqlite3.connect(db)) as c, c:
        c.executemany(
            "INSERT INTO session_summaries (ts, session_id, equipment, affected_units,"
            " status, user_question, diagnosis) VALUES (?, ?, ?, ?, ?, 'q', 'd')",
            [
                ((start + timedelta(minutes=n)).isoformat(), *row)
                for n, row in enumerate(rows)
            ],
        )
    return server


def _history(server, *args, **kwargs):
    return json.loads(server.query_history("2000", "2100", *args, **kwargs))


def _ids(answer):
    return sorted(s["session_id"] for s in answer["sessions"])


def _by_unit(server, unit, **kwargs):
    return json.loads(server.query_by_equipment(unit, **kwargs))


EXAMINED = ["affected", "examined", "no-verdict", "old", "old-normal"]


@pytest.mark.parametrize(
    "unit", ["RawWater_01", "raw_water_pump_1", "rawwater_01", " RawWater_01 "]
)
def test_a_name_or_an_id_finds_old_and_new_rows(audit, unit):
    assert _ids(_by_unit(audit, unit)) == EXAMINED
    assert _ids(_history(audit, unit)) == EXAMINED


@pytest.mark.parametrize("unit", ["RawWater_01", "raw_water_pump_1"])
def test_affected_only_counts_the_sessions_that_did_not_record_it(audit, unit):
    for answer in (
        _by_unit(audit, unit, affected_only=True),
        _history(audit, unit, affected_only=True),
    ):
        assert _ids(answer) == ["affected"]
        # Only "old": the others found nothing wrong, or no verdict at all.
        assert answer["affected_units_not_recorded"]["sessions"] == 1


def test_no_affected_session_is_not_reported_as_healthy(audit):
    with closing(sqlite3.connect(audit._DB_PATH)) as c, c:
        c.execute("DELETE FROM session_summaries WHERE session_id = 'affected'")
    answer = _by_unit(audit, "RawWater_01", affected_only=True)
    assert answer["sessions"] == []
    assert "It may have been this one" in str(answer["affected_units_not_recorded"])


def test_answers_use_names_and_keep_what_the_topology_does_not_know(audit):
    rows = {s["session_id"]: s for s in _history(audit)["sessions"]}
    assert rows["examined"]["equipment"] == "RawWater_01,UV_01"
    assert rows["examined"]["affected_units"] == "UV_01"
    assert rows["old"]["equipment"] == "RawWater_01,UV_01"
    assert rows["old"]["affected_units"] is None
    assert rows["near"]["equipment"] == "RawWater_010"
    one = json.loads(audit.get_session_summary("examined"))
    assert (one["equipment"], one["affected_units"]) == ("RawWater_01,UV_01", "UV_01")
    listed = json.loads(audit.list_incidents())
    assert "never means" in listed["note"]
    assert {s["session_id"]: s["affected_units"] for s in listed["incidents"]} == {
        "old": None,
        "near": None,
        "other": "UV_01",
        "examined": "UV_01",
        "affected": "RawWater_01",
    }
    assert "diagnosis" not in listed["incidents"][0]


def test_a_unit_the_plant_does_not_have_is_named_as_such(audit):
    answer = _by_unit(audit, "RawWater")
    assert answer["sessions"] == []
    assert "RawWater_01" in answer["unknown_unit"]
    # A unit since removed from the topology still finds its old sessions.
    assert _ids(_by_unit(audit, "RawWater_010")) == ["near"]


def test_affected_only_needs_a_unit(audit):
    assert audit.query_history("2000", "2100", affected_only=True).startswith("Error")


def test_without_the_topology_it_matches_what_is_stored(audit, monkeypatch, caplog):
    def broken():
        raise FileNotFoundError("topology.yaml")

    monkeypatch.setattr(audit._topo_loader, "load", broken)
    assert audit._load_units() == []
    assert "topology not read" in caplog.text
    monkeypatch.setattr(audit, "_UNITS", [])
    monkeypatch.setattr(audit, "_NAME_OF", {})
    assert _ids(_by_unit(audit, "RawWater_01")) == ["no-verdict", "old", "old-normal"]


def test_a_database_without_the_column_can_be_read(audit):
    with closing(sqlite3.connect(audit._DB_PATH)) as c, c:
        c.execute("ALTER TABLE session_summaries DROP COLUMN affected_units")
    answer = _by_unit(audit, "RawWater_01", affected_only=True)
    assert answer["affected_units_not_recorded"]["sessions"] == 3
