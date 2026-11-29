"""App A roster and product configuration for Phase 3.

Spec: .kiro/specs/app-a-family-caregiver/requirements.md.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.language_models.fake_chat_models import FakeListChatModel

from kinship.apps.a_family_caregiver.routing import route
from kinship.apps.a_family_caregiver.verifiers.benefits_nav_verifier import BenefitsNavVerifier
from kinship.apps.a_family_caregiver.verifiers.care_plan_reflector_verifier import (
    CarePlanReflectorVerifier,
)
from kinship.apps.a_family_caregiver.verifiers.family_comms_verifier import FamilyCommsVerifier
from kinship.apps.a_family_caregiver.verifiers.med_safety_verifier import MedSafetyVerifier
from kinship.apps.a_family_caregiver.verifiers.symptom_triage_verifier import SymptomTriageVerifier
from kinship.apps.a_family_caregiver.workers.benefits_nav import BenefitsNavWorker
from kinship.apps.a_family_caregiver.workers.care_plan_reflector import CarePlanReflectorWorker
from kinship.apps.a_family_caregiver.workers.family_comms import FamilyCommsWorker
from kinship.apps.a_family_caregiver.workers.med_safety import MedSafetyWorker
from kinship.apps.a_family_caregiver.workers.symptom_triage import SymptomTriageWorker
from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import InboundEvent, SubjectState, Verifier, Worker
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.nodes.common import PlanRoute, PlanRouter


@dataclass(frozen=True, slots=True)
class AppConfigA:
    """Immutable App A roster and product settings."""

    workers: tuple[Worker, ...] = field(
        default_factory=lambda: (
            MedSafetyWorker(),
            SymptomTriageWorker(),
            BenefitsNavWorker(),
            FamilyCommsWorker(),
            CarePlanReflectorWorker(),
        )
    )
    verifiers: tuple[Verifier, ...] = field(
        default_factory=lambda: (
            MedSafetyVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
            SymptomTriageVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
            BenefitsNavVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
            FamilyCommsVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
            CarePlanReflectorVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
        )
    )
    persona_reference: str = ".kiro/steering/persona-family-caregiver.md"
    channels: tuple[str, ...] = ("web", "whatsapp")
    escalation_policy: str = "FamilyCaregiverEscalationPolicy"
    knowledge_base_paths: tuple[Path, ...] = (Path("kinship/apps/a_family_caregiver/knowledge"),)

    @property
    def router(self) -> PlanRouter:
        kb = KBLoader()

        def routed(
            event: InboundEvent, state: SubjectState, workers: Mapping[str, Worker]
        ) -> PlanRoute | None:
            return route(event, state, workers, kb)

        return routed

    @property
    def worker_map(self) -> dict[str, Worker]:
        return {worker.name: worker for worker in self.workers}

    @property
    def verifier_map(self) -> dict[str, Verifier]:
        return {verifier.target_worker: verifier for verifier in self.verifiers}
