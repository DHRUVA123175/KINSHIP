"""Phase 4 timeout policy test: expiry defaults to safe escalation windows."""

from datetime import timedelta

from kinship.skeleton.nodes.hitl import HITLTimeoutPolicy


def test_hitl_timeout_policy_defaults_are_safe_and_configurable() -> None:
    policy = HITLTimeoutPolicy()
    assert policy.for_kind("EscalationConfirmation") == timedelta(hours=24)
    assert policy.for_kind("TeachBackFailure") == timedelta(hours=72)
    custom = HITLTimeoutPolicy(plan_approval=timedelta(minutes=5))
    assert custom.for_kind("PlanApproval") == timedelta(minutes=5)
