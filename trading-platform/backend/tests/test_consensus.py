"""The unanimous consensus engine: a trade happens only if EVERY rule passes."""
import random
from datetime import UTC, datetime

import pytest

from app.agents.base import Decision
from app.agents.registry import DEFAULT_POLICIES, DIRECTIONAL_RULES, resolve_required, validate_policy
from app.consensus import evaluate
from tests.conftest import make_proposal, report

REQUIRED = ["01", "02", "06", "07", "09", "10", "11", "12", "13", "14", "15", "16"]


def all_approve(prop):
    reps = {}
    for a in REQUIRED:
        rule = DIRECTIONAL_RULES[a]
        reps[a] = report(prop, a, Decision.APPROVE, prop.direction if rule == "required" else None)
    return reps


def run(prop, reps, **kw):
    args = {"risk_checks_passed": True, "critical_data_ok": True, "now": datetime.now(UTC), "still_valid": True}
    args.update(kw)
    return evaluate(prop, REQUIRED, reps, DIRECTIONAL_RULES, **args)


def test_unanimous_approval_trades():
    prop = make_proposal()
    out = run(prop, all_approve(prop))
    assert out.final_decision == "TRADE"
    assert len(out.approved) == len(REQUIRED)


@pytest.mark.parametrize("agent", REQUIRED)
def test_single_rejection_blocks(agent):
    prop = make_proposal()
    reps = all_approve(prop)
    reps[agent] = report(prop, agent, Decision.REJECT)
    out = run(prop, reps)
    assert out.final_decision == "NO_TRADE"
    assert agent in out.rejected


def test_multiple_rejections_block():
    prop = make_proposal()
    reps = all_approve(prop)
    for a in ("02", "13", "15"):
        reps[a] = report(prop, a, Decision.REJECT)
    out = run(prop, reps)
    assert out.final_decision == "NO_TRADE" and len(out.rejected) == 3


@pytest.mark.parametrize("decision", [Decision.ABSTAIN, Decision.ERROR, Decision.NOT_APPLICABLE])
@pytest.mark.parametrize("agent", ["02", "13", "15", "16"])
def test_non_approval_states_block(agent, decision):
    prop = make_proposal()
    reps = all_approve(prop)
    reps[agent] = report(prop, agent, decision)
    assert run(prop, reps).final_decision == "NO_TRADE"


@pytest.mark.parametrize("agent", REQUIRED)
def test_missing_response_timeout_blocks(agent):
    prop = make_proposal()
    reps = all_approve(prop)
    del reps[agent]
    out = run(prop, reps)
    assert out.final_decision == "NO_TRADE" and out.other[agent] == "MISSING"


def test_conflicting_direction_blocks():
    prop = make_proposal(direction="long")
    reps = all_approve(prop)
    reps["02"] = report(prop, "02", Decision.APPROVE, "short")
    out = run(prop, reps)
    assert out.final_decision == "NO_TRADE" and out.other["02"] == "DIRECTION_CONFLICT"


def test_required_directional_agent_without_direction_blocks():
    prop = make_proposal()
    reps = all_approve(prop)
    reps["14"] = report(prop, "14", Decision.APPROVE, None)
    assert run(prop, reps).final_decision == "NO_TRADE"


def test_optional_directional_conflict_blocks():
    prop = make_proposal(direction="long")
    reps = all_approve(prop)
    reps["07"] = report(prop, "07", Decision.APPROVE, "short")
    assert run(prop, reps).final_decision == "NO_TRADE"


def test_expired_approval_blocks():
    prop = make_proposal()
    reps = all_approve(prop)
    reps["09"] = report(prop, "09", Decision.APPROVE, ttl=-1)
    out = run(prop, reps)
    assert out.final_decision == "NO_TRADE" and out.other["09"] == "EXPIRED"


def test_approval_for_different_version_blocks():
    prop = make_proposal()
    reps = all_approve(prop)
    reps["15"] = report(prop, "15", Decision.APPROVE, version_hash="0" * 64)
    out = run(prop, reps)
    assert out.final_decision == "NO_TRADE" and out.other["15"] == "STALE_VERSION"


def test_material_change_invalidates_previous_approvals():
    prop = make_proposal(entry=100.0)
    reps = all_approve(prop)
    changed = make_proposal(entry=100.5)  # same id, new entry -> new version hash
    assert changed.version_hash != prop.version_hash
    out = run(changed, reps)
    assert out.final_decision == "NO_TRADE"
    assert all(v == "STALE_VERSION" for v in out.other.values())


@pytest.mark.parametrize("kw", [{"risk_checks_passed": False}, {"critical_data_ok": False}, {"still_valid": False},
                                {"kill_switch_active": True}])
def test_global_conditions_block(kw):
    prop = make_proposal()
    assert run(prop, all_approve(prop), **kw).final_decision == "NO_TRADE"


def test_unavailable_data_mode_blocks():
    prop = make_proposal(data_mode="UNAVAILABLE")
    assert run(prop, all_approve(prop)).final_decision == "NO_TRADE"


def test_veto_agents_must_be_required():
    prop = make_proposal()
    reps = all_approve(prop)
    req = [a for a in REQUIRED if a != "15"]
    out = evaluate(prop, req, reps, DIRECTIONAL_RULES, True, True, datetime.now(UTC))
    assert out.final_decision == "NO_TRADE"


def test_empty_required_list_refuses():
    prop = make_proposal()
    assert evaluate(prop, [], {}, DIRECTIONAL_RULES, True, True, datetime.now(UTC)).final_decision == "NO_TRADE"


def test_no_majority_voting_property():
    """Randomised: TRADE iff every required agent approved (never a majority)."""
    rng = random.Random(7)
    prop = make_proposal()
    for _ in range(500):
        reps = all_approve(prop)
        changed = [a for a in REQUIRED if rng.random() < 0.08]
        for a in changed:
            reps[a] = report(prop, a, rng.choice([Decision.REJECT, Decision.ABSTAIN, Decision.ERROR]))
        out = run(prop, reps)
        assert (out.final_decision == "TRADE") == (not changed)


def test_policy_resolution_never_drops_rejecting_or_disabled_agents():
    rules = DEFAULT_POLICIES["crypto"]
    integrations = {"x": {"configured": True}, "news": {"configured": False}, "macro": {"configured": False},
                    "onchain": {"configured": False}}
    required, excluded = resolve_required(rules, integrations, disabled={"02"})
    assert "02" in required  # disabled but required -> stays required (and will block)
    assert "04" in required and "05" in excluded
    assert all("not configured" in r for r in excluded.values())


def test_policy_cannot_make_core_agents_optional():
    rules = dict(DEFAULT_POLICIES["crypto"])
    rules["15"] = "not_applicable"
    assert any("15" in p for p in validate_policy(rules))
