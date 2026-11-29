"""Classify an inbound event into planning, reflection, or escalation.

Spec: .kiro/specs/outer-graph/requirements.md, sections 4.1 and 5. Deterministic safety routing
runs before the optional fast model classifier, on every channel, using the reviewed KB tables.
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage

from kinship.log import get_logger
from kinship.skeleton.contracts import Citation, EscalationSignal, ScheduledWake, UserTurn
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.knowledge.red_flags import match_red_flags
from kinship.skeleton.nodes.common import (
    GraphConfig,
    Intent,
    KinshipState,
    execute_node,
    text_from_event,
)

log = get_logger(__name__)


def red_flag_signals(config: GraphConfig, state: KinshipState, text: str) -> list[EscalationSignal]:
    """Deterministic KB red-flag screen, run on every channel before any model call.

    Each match becomes an escalation signal at its KB rule level, citing the inbound event, so the
    escalation handler always has evidence to decide on.
    """
    event_id = state.get("inbound_event_id")
    if not text or event_id is None:
        return []
    kb = config.knowledge or KBLoader()
    now = config.clock.now()
    return [
        EscalationSignal(
            code=match.code,
            observed_at=now,
            evidence=(Citation.to_event(event_id, at=now),),
            rule_level=match.level,
            assessed_level=match.level,
            raised_by="intent_classifier",
        )
        for match in match_red_flags(kb, config.app_id, text)
    ]


async def intent_classifier(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Choose a typed intent, never allowing a model to lower a deterministic escalation."""
    event = state.get("inbound")
    if event is None:
        raise ValueError("subject_loader must run before intent_classifier")
    text = text_from_event(event)

    async def work() -> dict[str, object]:
        is_document = isinstance(event, UserTurn) and event.attachment_kind is not None
        signals = [] if is_document else red_flag_signals(config, state, text)
        if signals:
            log.info(
                "red_flag_routed",
                codes=[signal.code for signal in signals],
                run_id=str(state.get("run_id", "unknown")),
            )
            return {"intent": "escalate", "escalation_signals": signals}
        if isinstance(event, ScheduledWake):
            return {"intent": "reflect"}

        intent: Intent = "plan"
        try:
            response = await config.llm.ainvoke(
                [
                    HumanMessage(
                        content=(
                            "Classify this care-coordination event as exactly one word: plan, "
                            "reflect, or escalate. Use plan for a normal synchronous user turn. "
                            f"Event text: {text[:500]}"
                        )
                    )
                ]
            )
            candidate = str(response.content).strip().casefold()
            if candidate in {"reflect", "escalate"}:
                intent = candidate  # type: ignore[assignment]  # validated literal membership
        except Exception as exc:  # noqa: BLE001 - classifier fallback boundary
            log.warning("intent_classifier_fallback", error=type(exc).__name__)
        return {"intent": intent}

    return await execute_node("intent_classifier", state, config.clock, work, tracer=config.tracer)
