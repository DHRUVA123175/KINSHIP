"""Construct the real Phase 5 tool registry from environment and injected memory."""

from __future__ import annotations

from kinship.skeleton.memory.backend import KinshipMemory
from kinship.skeleton.tools.africas_talking import AfricasTalkingTool
from kinship.skeleton.tools.base import RealToolBase
from kinship.skeleton.tools.medicare import MedicareEligibilityTool
from kinship.skeleton.tools.medlineplus import MedlinePlusTool
from kinship.skeleton.tools.ocr import OCRTool
from kinship.skeleton.tools.registry import ToolRegistry
from kinship.skeleton.tools.rxnorm import RxNormTool
from kinship.skeleton.tools.twilio import TwilioTool
from kinship.skeleton.tools.vec_recall import VecRecallTool
from kinship.skeleton.tools.who import WHOTool


def make_real_registry(memory: KinshipMemory | None = None) -> ToolRegistry:
    """Register all Phase 5 tools; real providers feature-flag themselves internally."""
    implementations: list[RealToolBase] = [
        RxNormTool(),
        MedlinePlusTool(),
        WHOTool(),
        MedicareEligibilityTool(),
        TwilioTool(),
        AfricasTalkingTool(),
        OCRTool(),
    ]
    implementations.append(VecRecallTool(memory))
    registry = ToolRegistry()
    for implementation in implementations:
        registry.register(implementation.as_tool())
    return registry
