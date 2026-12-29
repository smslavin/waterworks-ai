"""The configured trust mode is honored (spec Part III, gh-148).

ADVISORY runs through the same four loops and fakes as test_approval_flow.py.
Three things each stop a write there; each is tested without the other two.
"""

import asyncio
import json
import warnings

import pytest

import backend
import claude_loop
import control
import push
import reactive_loop
import recent_alerts
import session_store
import test_approval_flow as flow
import trust
from fieldworks.trust import TrustMode
from tool_dispatch import ToolCall

# Its fixtures: the four loops, the fake aggregator, and scratch storage.
loop, aggregator, _scratch_state = flow.loop, flow.aggregator, flow._scratch_state


@pytest.fixture
def advisory(monkeypatch):
    monkeypatch.setattr(trust, "MODE", TrustMode.ADVISORY)


@pytest.mark.parametrize(
    "configured, mode",
    [
        ("supervised", TrustMode.SUPERVISED),
        ("advisory", TrustMode.ADVISORY),
        # Not supported, so the stricter mode.
        ("collaborative", TrustMode.SUPERVISED),
        ("autonomous", TrustMode.SUPERVISED),
    ],
)
def test_which_mode_is_in_force(configured, mode):
    assert trust.in_force(configured) == mode


def test_this_plant_is_supervised():
    assert (trust.CONFIGURED, trust.MODE) == ("supervised", TrustMode.SUPERVISED)


# ── a recommendation ─────────────────────────────────────────────────────────


def test_a_proposal_is_recorded_and_shown_without_waiting(
    monkeypatch, advisory, loop, aggregator
):
    events, waited = flow._run(monkeypatch, loop, [[(flow.PROPOSE, flow.PROPOSAL)]])

    assert waited is None and control._pending == {}
    assert flow._writes(aggregator) == []
    row = flow._only_action()
    assert (row["decision"], row["outcome"]) == ("recommended", "not_executed")
    assert (row["operator_id"], row["auth_method"]) == (
        "trust-mode:advisory",
        "trust_mode",
    )
    assert (row["target"], row["value"]) == ("Chlorine_01", "2.8")
    (decided,) = flow._audit("action_decision")
    assert decided["decision"] == "recommended"
    assert decided["operator_id"] == "trust-mode:advisory"

    (shown,) = [e for e in events if e["type"].startswith("action_")]
    assert shown == {
        "type": "action_recommended",
        "action_id": row["action_id"],
        **flow.PROPOSAL,
    }
    (told,) = [e["result"] for e in events if e["type"] == "tool_result"]
    assert "no automatic action will be taken" in told


def test_a_write_after_a_recommendation_is_refused(
    monkeypatch, advisory, loop, aggregator
):
    script = [[(flow.PROPOSE, flow.PROPOSAL)], [(flow.SETPOINT, flow.EXACT)]]
    events, _ = flow._run(monkeypatch, loop, script, "approved")
    assert flow._writes(aggregator) == []
    assert len(flow._audit("unapproved_execution_blocked")) == 1
    assert flow._only_action()["outcome"] == "not_executed"
    assert any("ADVISORY" in e.get("result", "") for e in events)


# ── three guards, each alone ─────────────────────────────────────────────────


def test_guard_1_models_are_not_offered_the_writes(
    monkeypatch, advisory, loop, aggregator
):
    model = flow._Model([])
    flow._run(monkeypatch, loop, [], model=model)
    assert flow.PROPOSE in model.offered[0]
    assert not control.EXECUTION_TOOLS & model.offered[0]


PROPOSAL = {"session_id": "s1", **flow.PROPOSAL}


def test_guard_2_an_approval_makes_no_grant(monkeypatch, advisory):
    control.register("a1", PROPOSAL)
    assert control.resolve("a1", "approved") is True
    assert control._grants == {}


def test_guard_3_even_a_grant_does_not_run(monkeypatch, aggregator):
    # Granted in SUPERVISED, so guard 2 let it through.
    control.register("a1", PROPOSAL)
    control.resolve("a1", "approved")
    assert len(control._grants) == 1
    monkeypatch.setattr(trust, "MODE", TrustMode.ADVISORY)

    async def run():
        call = ToolCall(
            flow.SETPOINT,
            flow.EXACT,
            session_id="s1",
            call_tool=aggregator.call,
            action_timeout=1,
        )
        return [e async for e in call.events()]

    events = asyncio.run(run())
    assert aggregator.calls == []
    assert events[-1]["result"].startswith("Refused")


def test_an_unsupported_mode_never_writes(monkeypatch, loop, aggregator):
    """trust.in_force() rules this out; if it ever let one through, the turn
    fails and nothing is written."""
    monkeypatch.setattr(trust, "MODE", TrustMode.AUTONOMOUS)
    script = [[(flow.PROPOSE, flow.PROPOSAL)], [(flow.SETPOINT, flow.EXACT)]]
    events, _ = flow._run(monkeypatch, loop, script, "approved")
    assert flow._writes(aggregator) == []
    assert session_store.get_action_events() == []
    assert any(e["type"] == "error" for e in events)


# ── what the model and the operator are told ─────────────────────────────────


def test_the_prompt_follows_the_mode(monkeypatch):
    supervised = claude_loop.build_system_prompt("", "")
    assert "BLOCKS until the operator approves" in supervised
    monkeypatch.setattr(trust, "MODE", TrustMode.ADVISORY)
    advisory = claude_loop.build_system_prompt("", "")
    assert "ADVISORY trust mode" in advisory
    assert "set_setpoint(" not in advisory and "clear_fault(" not in advisory


def test_cascades_prompt_follows_the_mode(monkeypatch):
    import multi_agent_loop

    assert multi_agent_loop._EXECUTION_GUIDANCE in multi_agent_loop._ORCHESTRATOR_SYSTEM
    monkeypatch.setattr(trust, "MODE", TrustMode.ADVISORY)
    system = multi_agent_loop._orchestrator_system()
    assert multi_agent_loop._ADVISORY_GUIDANCE in system
    assert multi_agent_loop._EXECUTION_GUIDANCE not in system


@pytest.mark.parametrize("configured", ["supervised", "advisory", "autonomous"])
def test_the_pages_are_told_both_modes(monkeypatch, configured):
    from starlette.testclient import TestClient

    monkeypatch.setattr(trust, "CONFIGURED", configured)
    monkeypatch.setattr(trust, "MODE", trust.in_force(configured))
    site = TestClient(backend.app).get("/api/site").json()
    assert site["configured_trust_mode"] == configured.upper()
    assert site["trust_mode"] == trust.in_force(configured).value


EVENT = {"type": "action_recommended", "action_id": "a1", **flow.PROPOSAL}


def test_a_reactive_recommendation_reaches_every_page():
    sent = []

    async def gen():
        yield json.dumps(EVENT)

    asyncio.run(reactive_loop._collect_text(gen(), lambda e: sent.append(e) or 1))
    assert sent == [EVENT]


def test_a_phone_that_was_away_still_gets_it():
    recent_alerts.clear()
    for n in range(recent_alerts.MAX_RECOMMENDED + 5):
        recent_alerts.record({**EVENT, "action_id": str(n)})
    kept = recent_alerts.recommended_actions()
    assert len(kept) == recent_alerts.MAX_RECOMMENDED
    assert kept[0]["action_id"] == "24" and kept[0]["ts"]
    assert recent_alerts.pending_actions() == []
    recent_alerts.clear()


def test_the_push_does_not_say_approval():
    message = push.message_for(EVENT)
    assert "recommendation" in message["title"]
    assert "approval" not in str(message)


def test_the_app_starts_without_the_lifespan_warning(monkeypatch):
    """@asynccontextmanager had slipped from lifespan() to _log_trust_mode()."""
    from starlette.applications import Starlette

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Starlette(lifespan=backend.lifespan)
    assert not [w for w in caught if "lifespan" in str(w.message)]
