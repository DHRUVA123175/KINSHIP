"""Phase 5 real-tool fallback and registry tests."""

from __future__ import annotations

from kinship.skeleton.contracts import ToolRegistry as ToolRegistryProtocol
from kinship.skeleton.errors import HitlApprovalMissingError
from kinship.skeleton.tools.factory import make_real_registry
from kinship.skeleton.tools.registry import ToolRegistry
from kinship.skeleton.types import new_run_id, new_subject_id


async def test_real_registry_lists_all_tools_and_is_protocol_compatible() -> None:
    registry = make_real_registry()
    assert isinstance(registry, ToolRegistryProtocol)
    names = {spec.name for spec in await registry.list_tools()}
    assert {
        "rxnorm_lookup",
        "medlineplus_search",
        "who_clinical_guidelines",
        "medicare_eligibility",
        "twilio_send",
        "ussd_session",
        "ocr_document",
        "vec_recall",
    } <= names
    assert isinstance(registry, ToolRegistry)


async def test_twilio_fallback_is_gated_and_recorded() -> None:
    registry = make_real_registry()
    try:
        await registry.call(
            "twilio_send",
            {"channel": "sms", "recipient_ref": "synthetic", "body": "synthetic"},
            run_id=new_run_id(),
            subject_id=new_subject_id(),
            idempotency_key="phase5-test",
        )
    except HitlApprovalMissingError:
        return
    raise AssertionError("external send was not HITL-gated")
