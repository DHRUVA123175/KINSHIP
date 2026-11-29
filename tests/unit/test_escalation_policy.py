"""Phase 4 monotonic escalation-policy tests."""

from __future__ import annotations

from kinship.skeleton.contracts import Citation, EscalationLevel, EscalationSignal, SubjectState
from kinship.skeleton.policies.escalation import EscalationPolicy
from kinship.skeleton.types import new_event_id
from tests.support import T0, make_subject


def test_emergency_signal_has_an_emergency_floor() -> None:
    subject = make_subject()
    state = SubjectState.model_validate(
        {
            "subject": subject.model_dump(),
            "derived": {
                "subject_id": subject.subject_id,
                "app_id": subject.app_id,
                "profile": {},
                "baseline": {},
                "current_plan": {},
                "open_flags": [],
                "last_reflected_at": None,
                "version": 0,
                "computed_through": new_event_id(),
            },
            "recent_events": [],
        }
    )
    signal = EscalationSignal(
        code="SYN_RED_FLAG",
        observed_at=T0,
        evidence=(Citation.to_event(new_event_id(), at=T0),),
        assessed_level=EscalationLevel.EMERGENCY,
        raised_by="test",
    )
    assert signal.floor is EscalationLevel.EMERGENCY
    assert EscalationPolicy("a_family_caregiver").version.startswith("phase4")
    assert state.subject.app_id == "a_family_caregiver"
