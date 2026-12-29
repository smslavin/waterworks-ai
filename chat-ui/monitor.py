"""MQTT anomaly monitor. Watches PLANT_TOPIC_ROOT/# (default Plant/WTP/#) against
topology normal ranges.

Severity comes from LadybugDB via memory-mcp's get_severity_for_attribute
tool (fieldworks-core#6/#7) rather than static topology.yaml alarm_lo/
alarm_hi config — fetched at startup (see load_severities), not
per-message, so the synchronous _on_message callback never needs to await.

load_severities is *not* awaited by AnomalyMonitor.start() — the caller
(backend.py's lifespan) spawns it as a tracked background task instead, so a
slow/unreachable memory-mcp doesn't stall chat-ui's own startup (see
backend.py's _ensure_monitor_started). Until a severity has loaded, its
attribute uses _DEFAULT_SEVERITY, and /api/health reports alarm_severities
as an error.
"""

import asyncio
import json
import logging
import os
import threading
import time
from collections.abc import Iterable

import paho.mqtt.client as mqtt

from mcp_client import call_mcp_tool
from topology import load as _load_topology

logger = logging.getLogger(__name__)

PLANT_TOPIC_ROOT = os.environ.get("PLANT_TOPIC_ROOT", "Plant/WTP")
# Seconds without a live message before a signal's last value is old and says
# nothing about the present (gh-147). Must be longer than the slowest tag's
# publish interval, or that tag's violations keep restarting. 0: no limit.
SIGNAL_SILENT_AFTER = float(os.environ.get("SIGNAL_SILENT_AFTER", "60"))

_topology = _load_topology()
_DEFAULT_SEVERITY = "warning"  # used until load_severities() has the real one
SEVERITY_RETRY_SECONDS = 10.0
_severities_loaded = False


def _build_normal_map() -> dict[tuple, dict]:
    """Return {(instance_name, attribute_name): {normal, eq_type, type_id,
    attr_id, severity_below, severity_above}} for all numeric attributes.
    Boolean/discrete attributes (e.g. Running) aren't watched for threshold
    excursions, matching the original topology.yaml-based behavior.
    """
    result = {}
    for eq_type in _topology.equipment_types:
        instances = [
            i for i in _topology.equipment_instances if i.type_id == eq_type.id
        ]
        for attr in eq_type.attributes:
            if attr.data_type != "numeric":
                continue
            for inst in instances:
                result[(inst.name, attr.name)] = {
                    "normal": (attr.normal_range.min, attr.normal_range.max),
                    "eq_type": eq_type.name,
                    "type_id": eq_type.id,
                    "attr_id": attr.id,
                    "severity_below": _DEFAULT_SEVERITY,
                    "severity_above": _DEFAULT_SEVERITY,
                }
    return result


_NORMAL_MAP = _build_normal_map()
_UNITS = frozenset(instance for instance, _ in _NORMAL_MAP)


def _is_silent(last_seen: float, now: float) -> bool:
    return 0 < SIGNAL_SILENT_AFTER < now - last_seen


async def load_severities(aggregator_url: str) -> None:
    """Fetch every severity, and ask again for the ones that failed until each
    has an answer. chat-ui usually starts before memory-mcp is ready, and an
    alarm on the default severity may be a critical one (gh-157)."""
    global _severities_loaded
    _severities_loaded = False
    failed = await _populate_severities(aggregator_url)
    if failed:
        logger.warning(
            "%d alarm severities not loaded: those alarms count as %r. "
            "Trying again every %.0fs",
            len(failed),
            _DEFAULT_SEVERITY,
            SEVERITY_RETRY_SECONDS,
        )
    while failed:
        await asyncio.sleep(SEVERITY_RETRY_SECONDS)
        # One first, a different one each time: while memory-mcp is down, every
        # failed call is a line in the log.
        probe, *rest = failed
        if await _populate_severities(aggregator_url, [probe]):
            failed = [*rest, probe]
        else:
            failed = await _populate_severities(aggregator_url, rest)
    _severities_loaded = True
    logger.info("Alarm severities loaded")


def severities_loaded() -> bool:
    return _severities_loaded


async def _populate_severities(
    aggregator_url: str, lookups: Iterable[tuple[str, str, str]] | None = None
) -> list[tuple[str, str, str]]:
    """Ask memory-mcp once for each severity in lookups (default: all of them)
    and put the answers in _NORMAL_MAP. Returns the lookups that failed.

    Severity is keyed by (type_id, attr_id) in LadybugDB, not by equipment
    instance — every instance of the same equipment type shares one answer.
    _NORMAL_MAP is indexed per-instance (that's the key _on_message needs
    for its MQTT-topic lookup), so looping over it directly would ask the
    same (type_id, attr_id, condition) question once per instance instead of
    once per distinct type. Ask per distinct type, then fan each answer back
    out to every instance sharing it — on the current topology this cuts the
    call count roughly in half (~50 lookups down to the ~24 that are actually
    distinct).
    """
    if lookups is None:
        lookups = {
            (meta["type_id"], meta["attr_id"], condition)
            for meta in _NORMAL_MAP.values()
            for condition in ("below_min", "above_max")
        }
    severities: dict[tuple, str] = {}
    failed = []
    for lookup in lookups:
        type_id, attr_id, condition = lookup
        try:
            raw = await call_mcp_tool(
                "memory__get_severity_for_attribute",
                {"type_id": type_id, "attr_id": attr_id, "condition": condition},
                aggregator_url,
            )
            # A failed call returns "Error...", which isn't JSON. null is an
            # answer: no fault mode covers this one, so it keeps the default.
            severity = json.loads(raw)
        except Exception as e:
            logger.debug("severity lookup %s failed: %s", lookup, e)
            failed.append(lookup)
            continue
        if severity:
            severities[lookup] = severity

    for meta in _NORMAL_MAP.values():
        pair = (meta["type_id"], meta["attr_id"])
        below = severities.get((*pair, "below_min"))
        if below:
            meta["severity_below"] = below
        above = severities.get((*pair, "above_max"))
        if above:
            meta["severity_above"] = above
    return failed


class AnomalyMonitor:
    def __init__(
        self, broker_url: str, aggregator_url: str, min_duration: float = 30.0
    ):
        host, port = (
            broker_url.split(":") if ":" in broker_url else (broker_url, "1883")
        )
        self._host = host
        self._port = int(port)
        self._aggregator_url = aggregator_url
        self._min_duration = min_duration
        # Bounded: this monitor now runs unconditionally (see backend.py's
        # lifespan), independent of whether anything is consuming .events()
        # (only the reactive escalation task does, gated behind
        # REACTIVE_ENABLED). status_level() reads the window directly,
        # not this queue, so dropping on overflow when there's no active
        # consumer is safe. A full queue drops the new anomaly and keeps the
        # old ones, so events() empties it before it delivers anything.
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._loop = None
        # paho 2.x requires CallbackAPIVersion
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
        self._client.reconnect_delay_set(min_delay=1, max_delay=60)
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        self._init_state()

    def _init_state(self) -> None:
        # Out-of-range (instance, attribute) -> violation state. Written from
        # paho's loop_start() network thread (_on_message) and read from the
        # event loop (status_level(), on the /api/plant-status heartbeat
        # path). Both sides hold the lock: a snapshot copy on the read side
        # alone wouldn't fix a torn read of a nested value (e.g.
        # window[key]["value"] = value racing a v.get("severity") read).
        self._window: dict[tuple, dict] = {}
        self._window_lock = threading.Lock()
        # When each unit last sent a live message on any tag, under the same
        # lock. A unit not heard from yet counts from the monitor's start.
        self._started = time.time()
        self._heard: dict[str, float] = {}
        # Topics already warned about for unparseable payloads, so a device
        # stuck sending garbage warns once until it recovers. Only touched
        # from the network thread, so it needs no lock.
        self._warned_topics: set[str] = set()

    def status_level(self) -> str:
        """Worst-of severity across everything currently out of range, and at
        least Anomaly Detected while a unit has no live reading, in the
        Normal/Anomaly Detected/Fault Detected vocabulary used
        everywhere else (session_summaries.status, specialist FINDINGS) rather
        than monitor's own raw warning/critical labels — so status_heartbeat.py
        can compare this directly against a specialist-generated status without
        a separate mapping step. This is the raw threshold read, not Deadband's
        verified verdict (see reactive_loop.py) — cheap and always-on by design,
        so it can be more sensitive to noise than an escalation trigger would
        be; the narrative half of the heartbeat still goes through a real
        diagnosis, which accounts for that.
        """
        now = time.time()
        with self._window_lock:
            for key, violation in list(self._window.items()):
                last_seen = violation.get("last_seen", violation["violation_start"])
                if _is_silent(last_seen, now):
                    del self._window[key]
            if any(v.get("severity") == "critical" for v in self._window.values()):
                return "Fault Detected"
            if self._window or any(
                _is_silent(self._heard.get(unit, self._started), now) for unit in _UNITS
            ):
                return "Anomaly Detected"
            return "Normal"

    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            client.subscribe(f"{PLANT_TOPIC_ROOT}/#")
            logger.info("Anomaly monitor connected to MQTT broker")
        else:
            logger.error("Anomaly monitor MQTT connect failed  rc=%d", rc)

    def _on_message(self, client, userdata, msg):
        # The broker's stored copy, sent when we subscribe. It may be days old.
        if msg.retain:
            return
        try:
            parts = msg.topic.split("/")
            if len(parts) != 5:
                return
            _, _, eq_type, instance_id, attribute = parts
            key = (instance_id, attribute)
            if key not in _NORMAL_MAP:
                # Not watched for excursions (e.g. Running), but a sign of life.
                if instance_id in _UNITS:
                    with self._window_lock:
                        self._heard[instance_id] = time.time()
                return
            meta = _NORMAL_MAP[key]
            value = float(msg.payload.decode())
            # Parseable again — clear any standing "already warned" state for
            # this topic so a future parse failure warns again (see except
            # block below).
            self._warned_topics.discard(msg.topic)
            lo, hi = meta["normal"]
            now = time.time()

            span = hi - lo
            in_normal = lo <= value <= hi
            minor_excursion = (value < lo and (lo - value) < 0.02 * span) or (
                value > hi and (value - hi) < 0.02 * span
            )

            anomaly = None
            with self._window_lock:
                self._heard[instance_id] = now
                violation = self._window.get(key)
                if violation is not None:
                    last_seen = violation.get("last_seen", violation["violation_start"])
                    if _is_silent(last_seen, now):
                        # Nobody knows what it did in between, so the gap is
                        # not fault time.
                        del self._window[key]
                    else:
                        violation["last_seen"] = now
                if in_normal or minor_excursion:
                    if key in self._window:
                        # Value returned toward normal — start a grace period rather than
                        # immediately resetting. Oscillating faults (level_sensor_fault)
                        # briefly cross back into range; only truly clear after 10s sustained.
                        ws = self._window[key].setdefault("recovery_start", now)
                        if now - ws >= 10.0:
                            self._window.pop(key, None)
                else:
                    condition = "below_min" if value < lo else "above_max"
                    severity = (
                        meta["severity_below"]
                        if condition == "below_min"
                        else meta["severity_above"]
                    )

                    if key not in self._window:
                        self._window[key] = {
                            "violation_start": now,
                            "last_seen": now,
                            "condition": condition,
                            "severity": severity,
                            "value": value,
                        }
                    else:
                        # Back in significant violation — cancel any pending recovery
                        self._window[key].pop("recovery_start", None)
                        self._window[key]["value"] = value
                        # It may have loaded since the violation began.
                        self._window[key]["severity"] = severity
                        elapsed = now - self._window[key]["violation_start"]
                        # Re-queue every min_duration seconds while the fault persists.
                        # The reactive loop's _can_trigger (cooldown + _active) handles
                        # deduplication. A permanent fired=True flag caused silently
                        # dropped faults when _MAX_CONCURRENT was full — those instances
                        # would never re-trigger after being blocked.
                        last_fire = self._window[key].get("last_fire", 0)
                        if (
                            elapsed >= self._min_duration
                            and now - last_fire >= self._min_duration
                        ):
                            self._window[key]["last_fire"] = now
                            anomaly = {
                                "instance_id": instance_id,
                                "equipment_type": eq_type,
                                "attribute": attribute,
                                "current_value": value,
                                "normal_range": [lo, hi],
                                "condition": condition,
                                "severity": severity,
                                "duration_seconds": elapsed,
                            }

            if anomaly is not None and self._loop:
                self._loop.call_soon_threadsafe(self._enqueue, anomaly)
        except Exception as e:
            # Default log level is INFO — logger.debug here would make a
            # device stuck sending garbage (a unit string, JSON, a bad
            # payload) silently and permanently stop being monitored, with
            # no visible sign of it. Bounded to one warning per topic until
            # it recovers (see the _warned_topics.discard above) so a device
            # wedged in a parse-failure loop doesn't spam the log forever.
            if msg.topic not in self._warned_topics:
                logger.warning(
                    "monitor: failed to parse/process message on topic %s "
                    "(payload=%r): %s",
                    msg.topic,
                    msg.payload,
                    e,
                )
                self._warned_topics.add(msg.topic)

    def _enqueue(self, anomaly: dict) -> None:
        try:
            self._queue.put_nowait(anomaly)
        except asyncio.QueueFull:
            pass  # no active consumer draining .events() right now — see __init__

    async def start(self):
        self._loop = asyncio.get_event_loop()
        # load_severities is intentionally not awaited here — see the
        # module docstring. The caller (backend.py's _ensure_monitor_started)
        # spawns it as a tracked background task so a slow/unreachable
        # memory-mcp only delays real severities, not chat-ui's own startup
        # or this monitor's MQTT connect below.
        self._client.connect_async(self._host, self._port)
        self._client.loop_start()
        logger.info("Anomaly monitor started (min_duration=%.0fs)", self._min_duration)

    async def events(self):
        """Anomalies from now on. What was queued while nobody listened is old,
        and a fault that persists queues again within min_duration."""
        while not self._queue.empty():
            self._queue.get_nowait()
        while True:
            yield await self._queue.get()
