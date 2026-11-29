/**
 * TanStack Query option factories shared by Server Components (fetchQuery) and Client
 * Components (useQuery). Keys never include the client instance, so server-prefetched data
 * hydrates into the same cache entries the browser reads.
 */
import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";

import type { ApiClient, CitationSource, SubjectAudit } from "@/lib/api";

export const AUDIT_PAGE_SIZE = 500;

export const queryKeys = {
  me: ["me"] as const,
  health: ["health"] as const,
  subjects: ["subjects"] as const,
  subject: (id: string) => ["subjects", id] as const,
  turns: (subjectId: string) => ["subjects", subjectId, "turns"] as const,
  recentEvents: (subjectId: string, tail: number) => ["subjects", subjectId, "events", "tail", tail] as const,
  audit: (subjectId: string) => ["subjects", subjectId, "audit"] as const,
  chain: (subjectId: string) => ["subjects", subjectId, "chain"] as const,
  reflections: (subjectId: string) => ["subjects", subjectId, "reflections"] as const,
  turnAudit: (turnId: string) => ["turns", turnId, "audit"] as const,
  hitl: (turnId: string) => ["turns", turnId, "hitl"] as const,
  citation: (subjectId: string, source: CitationSource, ref: string) =>
    ["subjects", subjectId, "citation", source, ref] as const,
};

export const meQuery = (api: ApiClient) => queryOptions({ queryKey: queryKeys.me, queryFn: () => api.me() });

export const healthQuery = (api: ApiClient) =>
  queryOptions({ queryKey: queryKeys.health, queryFn: () => api.health(), staleTime: 60_000 });

export const subjectsQuery = (api: ApiClient) =>
  queryOptions({ queryKey: queryKeys.subjects, queryFn: () => api.listSubjects({ limit: 200 }) });

export const subjectQuery = (api: ApiClient, id: string) =>
  queryOptions({ queryKey: queryKeys.subject(id), queryFn: () => api.getSubject(id) });

export const turnsQuery = (api: ApiClient, subjectId: string) =>
  queryOptions({ queryKey: queryKeys.turns(subjectId), queryFn: () => api.listTurns(subjectId, 20) });

export const recentEventsQuery = (api: ApiClient, subjectId: string, tail = 15) =>
  queryOptions({
    queryKey: queryKeys.recentEvents(subjectId, tail),
    queryFn: () => api.subjectAudit(subjectId, { tail }),
  });

export const reflectionsQuery = (api: ApiClient, subjectId: string) =>
  queryOptions({ queryKey: queryKeys.reflections(subjectId), queryFn: () => api.listReflections(subjectId, 52) });

export const turnAuditQuery = (api: ApiClient, turnId: string) =>
  queryOptions({ queryKey: queryKeys.turnAudit(turnId), queryFn: () => api.turnAudit(turnId) });

export const hitlQuery = (api: ApiClient, turnId: string) =>
  queryOptions({ queryKey: queryKeys.hitl(turnId), queryFn: () => api.getHitl(turnId) });

export const chainQuery = (api: ApiClient, subjectId: string) =>
  queryOptions({
    queryKey: queryKeys.chain(subjectId),
    queryFn: () => api.subjectAudit(subjectId, { limit: 1, verifyChain: true }),
    staleTime: 0,
  });

export const citationQuery = (api: ApiClient, subjectId: string, source: CitationSource, ref: string) =>
  queryOptions({
    queryKey: queryKeys.citation(subjectId, source, ref),
    queryFn: () => api.resolveCitation(subjectId, source, ref),
    staleTime: 5 * 60_000,
  });

export const auditInfiniteQuery = (api: ApiClient, subjectId: string) =>
  infiniteQueryOptions({
    queryKey: queryKeys.audit(subjectId),
    queryFn: ({ pageParam }) => api.subjectAudit(subjectId, { afterSeq: pageParam, limit: AUDIT_PAGE_SIZE }),
    initialPageParam: 0,
    getNextPageParam: (last: SubjectAudit) => last.next_after_seq ?? undefined,
  });
