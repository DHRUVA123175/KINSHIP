"""Typed failures raised across skeleton seams.

Spec: .kiro/specs/skeleton-contract/requirements.md, section 10.
Expected negative outcomes (a failed
verification, no escalation) are values, not exceptions; these classes are for real failures.
"""


class KinshipError(Exception):
    """Base class for every KINSHIP failure."""


class ConfigurationError(KinshipError):
    """Settings are missing, inconsistent, or unsafe for the selected environment."""


class KBLoadError(KinshipError):
    """A knowledge-base file is missing, malformed, or uncited."""


class SubjectNotFoundError(KinshipError):
    """No subject exists with the requested id."""


class SubjectExistsError(KinshipError):
    """A subject with this id was already created."""


class VersionConflictError(KinshipError):
    """Optimistic concurrency failure: derived state moved past the expected version."""


class InvalidMutationError(KinshipError):
    """A state mutation cannot apply to the current derived state."""


class CitationUnresolvedError(KinshipError):
    """A citation points at an event, tool call, or document that does not exist."""


class CrossSubjectReferenceError(KinshipError):
    """Data for one subject references another subject's records."""


class EpisodicSourceError(KinshipError):
    """An episodic memory does not point at an existing event of the same subject."""


class AppendOnlyViolationError(KinshipError):
    """Someone attempted to update or delete an append-only record."""


class ReservedEventTypeError(KinshipError):
    """A caller tried to append an event reserved for the memory layer."""


class ToolNotFoundError(KinshipError):
    """The registry has no tool with this name."""


class ToolNotPermittedError(KinshipError):
    """The tool exists but is outside the caller's scoped allowance."""


class HitlApprovalMissingError(KinshipError):
    """An external-send tool was called without an approved HITL decision."""


class InboundAuthError(KinshipError):
    """An inbound webhook failed provider signature verification."""


class RosterIncompleteError(KinshipError):
    """An app roster has a worker without exactly one verifier."""


class TokenBudgetExceededError(KinshipError):
    """A turn would exceed its token budget."""
