"""Resolve and render citations before any channel delivery.

Spec: .kiro/specs/outer-graph/requirements.md, section 5; .kiro/steering/citation-policy.md.
Events resolve through the MemoryBackend, tool calls through the ToolRegistry records (same
subject only), and documents through the KB loader at their exact version.
"""

from __future__ import annotations

from uuid import UUID

from kinship.log import get_logger
from kinship.skeleton.contracts import Citation, CitationSource, Claim
from kinship.skeleton.knowledge.loader import KBLoader
from kinship.skeleton.nodes.common import GraphConfig, KinshipState, emit_progress, execute_node
from kinship.skeleton.types import EventId, SubjectId, ToolCallId

log = get_logger(__name__)


def citation_code(ref: str) -> str:
    """Create a short stable channel reference code without exposing a UUID."""
    return f"K{sum(ref.encode('utf-8')) % 4095:03X}"


async def resolves(citation: Citation, subject_id: SubjectId, config: GraphConfig) -> bool:  # noqa: PLR0911
    """True when the citation resolves for this subject (citation-policy.md, rule 2)."""
    if citation.source is CitationSource.EVENT:
        try:
            event = await config.memory.get_event(EventId(UUID(citation.ref)))
        except ValueError:
            return False
        if event is None or event.subject_id != subject_id:
            return False
        return not citation.quote or citation.quote in str(event.payload)
    if citation.source is CitationSource.TOOL_CALL:
        try:
            record = await config.tools.get_record(ToolCallId(UUID(citation.ref)))
        except ValueError:
            return False
        # A tool call made for another subject is a cross-subject citation (rule 4).
        return record is not None and record.subject_id == subject_id
    if not citation.ref.startswith(f"kb://{config.app_id}/"):
        return False
    content = (config.knowledge or KBLoader()).resolve_document(citation.ref)
    return content is not None and (not citation.quote or citation.quote in content)


async def citation_builder(state: KinshipState, config: GraphConfig) -> dict[str, object]:
    """Drop claims whose citations do not all resolve, then render the cited response.

    An unresolved claim is dropped and logged as ``CITATION_UNRESOLVED``; it never fails the
    turn (citation-policy.md, rule 2; found by .kiro/pbt/citation-properties.py, C3).
    """
    claims = state.get("aggregated_output") or ()
    subject_id = state.get("subject_id")
    if subject_id is None:
        raise ValueError("subject_loader must run before citation_builder")

    async def work() -> dict[str, object]:
        resolved: list[Claim] = []
        for claim in claims:
            checks = [await resolves(c, subject_id, config) for c in claim.citations]
            if claim.citations and all(checks):
                resolved.append(claim)
            else:
                log.warning(
                    "claim_dropped",
                    defect="CITATION_UNRESOLVED",
                    claim_id=str(claim.claim_id),
                    run_id=str(state.get("run_id", "unknown")),
                    unresolved=sum(1 for ok in checks if not ok),
                )
        await emit_progress("citation_coverage", {"claims": len(claims), "rendered": len(resolved)})
        text_parts = [
            f"{claim.text} " + "".join(f"[{citation_code(c.ref)}]" for c in claim.citations)
            for claim in resolved
        ]
        return {
            "aggregated_output": tuple(resolved),
            "response_text": "\n".join(text_parts),
            "citations": [citation for claim in resolved for citation in claim.citations],
        }

    return await execute_node("citation_builder", state, config.clock, work, tracer=config.tracer)
