# Design: kinship-scheduler

The scheduler is an internal KINSHIP contract. It routes scheduled and inbound events through the
same Inbound Event Router as synchronous user turns, preserving subject isolation, idempotency,
auditability, and the outer graph topology. Its manifest schema is copied from the original outer
graph specification in `requirements.md`; no Kiro IDE event semantics are substituted.

The Kiro IDE hook schema is documented in the requirements file because the two systems must not be
confused: Kiro can run editor hooks, while KINSHIP wakes a care graph for real-world events.
