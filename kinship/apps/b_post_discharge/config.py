"""App B roster and product configuration for Phase 3.

Spec: .kiro/specs/app-b-post-discharge/requirements.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from langchain_core.language_models.fake_chat_models import FakeListChatModel

from kinship.apps.b_post_discharge.routing import route
from kinship.apps.b_post_discharge.verifiers.adherence_monitor_verifier import (
    AdherenceMonitorVerifier,
)
from kinship.apps.b_post_discharge.verifiers.chw_briefing_verifier import CHWBriefingVerifier
from kinship.apps.b_post_discharge.verifiers.danger_sign_triage_verifier import (
    DangerSignTriageVerifier,
)
from kinship.apps.b_post_discharge.verifiers.discharge_parser_verifier import (
    DischargeParserVerifier,
)
from kinship.apps.b_post_discharge.verifiers.health_educator_verifier import HealthEducatorVerifier
from kinship.apps.b_post_discharge.workers.adherence_monitor import AdherenceMonitorWorker
from kinship.apps.b_post_discharge.workers.chw_briefing import CHWBriefingWorker
from kinship.apps.b_post_discharge.workers.danger_sign_triage import DangerSignTriageWorker
from kinship.apps.b_post_discharge.workers.discharge_parser import DischargeParserWorker
from kinship.apps.b_post_discharge.workers.health_educator import HealthEducatorWorker
from kinship.apps.worker_support import make_mock_tool_registry
from kinship.skeleton.contracts import Verifier, Worker
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.nodes.common import PlanRouter


@dataclass(frozen=True, slots=True)
class AppConfigB:
    """Immutable App B roster and product settings."""

    workers: tuple[Worker, ...] = field(
        default_factory=lambda: (
            DischargeParserWorker(),
            HealthEducatorWorker(),
            AdherenceMonitorWorker(),
            DangerSignTriageWorker(),
            CHWBriefingWorker(),
        )
    )
    verifiers: tuple[Verifier, ...] = field(
        default_factory=lambda: (
            DischargeParserVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
            HealthEducatorVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
            AdherenceMonitorVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
            DangerSignTriageVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
            CHWBriefingVerifier(
                llm=FakeListChatModel(responses=["pass"]),
                tools=make_mock_tool_registry(),
                kb=KBLoader(),
            ),
        )
    )
    persona_reference: str = ".kiro/steering/persona-chw.md"
    channels: tuple[str, ...] = ("sms", "ussd", "web")
    escalation_policy: str = "PostDischargeEscalationPolicy"
    knowledge_base_paths: tuple[Path, ...] = (Path("kinship/apps/b_post_discharge/knowledge"),)

    @property
    def router(self) -> PlanRouter:
        return route

    @property
    def worker_map(self) -> dict[str, Worker]:
        return {worker.name: worker for worker in self.workers}

    @property
    def verifier_map(self) -> dict[str, Verifier]:
        return {verifier.target_worker: verifier for verifier in self.verifiers}
