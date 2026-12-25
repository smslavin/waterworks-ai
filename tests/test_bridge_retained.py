"""The bridge doesn't store the broker's retained copies (gh-128). InfluxDB
stamps a point on arrival, so each reconnect gave a dead sensor a new-looking
one."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

_BRIDGE = Path(__file__).parent.parent / "mqtt-influx-bridge" / "bridge.py"


@pytest.fixture
def bridge(monkeypatch):
    # Importing it sets up a log file, loads .env and starts a write thread.
    monkeypatch.setattr("fieldworks.service_logging.setup_logging", lambda *a: None)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    monkeypatch.setenv("INFLUXDB_URL", "http://127.0.0.1:1")
    spec = importlib.util.spec_from_file_location("bridge_under_test", _BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.write_api.close()
    module.written = []
    module.write_api = SimpleNamespace(
        write=lambda bucket, record: module.written.append(record.to_line_protocol())
    )
    yield module
    module.influx.close()


def _message(topic, payload, retain):
    return SimpleNamespace(topic=topic, payload=payload, retain=retain)


@pytest.mark.parametrize(
    "topic, payload",
    [
        ("Plant/WTP/Pump/RawWater_01/Flow", b"281.5"),
        ("Plant/WTP/Events/FaultInjected", b'{"target": "UV_01", "mode": "normal"}'),
    ],
    ids=["reading", "fault event"],
)
def test_only_live_messages_are_stored(bridge, topic, payload):
    bridge.on_message(None, None, _message(topic, payload, retain=True))
    assert bridge.written == []
    bridge.on_message(None, None, _message(topic, payload, retain=False))
    assert len(bridge.written) == 1
