/**
 * Typed KINSHIP API client (ky + zod).
 *
 * Every response is validated against a zod schema that mirrors kinship/api/schemas.py, so a
 * backend contract change fails loudly at the boundary instead of deep in a component. The same
 * client runs in two places:
 *
 * - Browser: `browserApi`, which calls the same-origin `/api/proxy` route. The proxy attaches a
 *   server-minted API token; the browser never holds one.
 * - Server components: `createApiClient` with the backend URL and a bearer token (lib/server-api.ts).
 *
 * Errors are normalized to `ApiRequestError` carrying the backend envelope
 * `{"error": {"code", "message", "request_id"}}`.
 */
import ky, { isHTTPError, isKyError, type KyInstance, type Options } from "ky";
import { z } from "zod";

// zod's JIT probes `new Function`, which the Content-Security-Policy forbids (no 'unsafe-eval').
// Running jitless keeps validation identical without triggering CSP violations.
z.config({ jitless: true });

// ---------------------------------------------------------------------------- primitives
const datetime = z.iso.datetime({ offset: true });
const id = z.uuid();
export const jsonObjectSchema = z.record(z.string(), z.json());
export type JsonObject = z.infer<typeof jsonObjectSchema>;
export type JsonValue = z.infer<ReturnType<typeof z.json>>;

export const CITATION_SOURCES = ["event", "tool_call", "document"] as const;
export type CitationSource = (typeof CITATION_SOURCES)[number];

export const citationSchema = z.object({
  source: z.enum(CITATION_SOURCES),
  ref: z.string().min(1),
  locator: z.string().nullish(),
  quote: z.string().nullish(),
  retrieved_at: datetime,
});
export type Citation = z.infer<typeof citationSchema>;

export const ESCALATION_LEVELS = ["none", "monitor", "routine", "urgent", "emergency"] as const;
export type EscalationLevel = (typeof ESCALATION_LEVELS)[number];

export const APP_IDS = ["a_family_caregiver", "b_post_discharge"] as const;
export type AppId = (typeof APP_IDS)[number];
export const APP_ROUTE: Record<AppId, "a" | "b"> = {
  a_family_caregiver: "a",
  b_post_discharge: "b",
};

export const CHANNELS = ["web", "sms", "whatsapp", "ussd"] as const;
export type Channel = (typeof CHANNELS)[number];
export const CONTACT_CHANNELS = ["sms", "whatsapp", "ussd"] as const;
export type ContactChannel = (typeof CONTACT_CHANNELS)[number];

// ---------------------------------------------------------------------------- resources
export const errorEnvelopeSchema = z.object({
  error: z.object({ code: z.string(), message: z.string(), request_id: z.string() }),
});

export const meSchema = z.object({
  sub: z.string(),
  roles: z.array(z.string()),
  auth_method: z.enum(["bearer", "cookie"]),
  expires_at: datetime,
});
export type Me = z.infer<typeof meSchema>;

export const healthSchema = z.object({ status: z.literal("ok"), env: z.string() });

export const flagSchema = z.object({
  flag_id: z.string(),
  code: z.string(),
  level: z.enum(ESCALATION_LEVELS),
  opened_at: datetime,
  review_by: datetime.nullable(),
  evidence: z.array(citationSchema),
});
export type Flag = z.infer<typeof flagSchema>;

export const subjectSchema = z.object({
  subject_id: id,
  app_id: z.string(),
  timezone: z.string(),
  locale: z.string(),
  created_at: datetime,
  profile: jsonObjectSchema,
  baseline: jsonObjectSchema,
  current_plan: jsonObjectSchema,
  open_flags: z.array(flagSchema),
  last_reflected_at: datetime.nullable(),
  version: z.number().int(),
  contact_channels: z.array(z.string()),
});
export type Subject = z.infer<typeof subjectSchema>;

export const subjectSummarySchema = z.object({
  subject_id: id,
  app_id: z.string(),
  timezone: z.string(),
  locale: z.string(),
  created_at: datetime,
  version: z.number().int(),
  open_flag_count: z.number().int(),
  access_role: z.string(),
});
export type SubjectSummary = z.infer<typeof subjectSummarySchema>;

export const subjectListSchema = z.object({
  items: z.array(subjectSummarySchema),
  next_cursor: id.nullable(),
});

export const TURN_STATUSES = ["queued", "running", "paused", "completed", "failed"] as const;
export type TurnStatus = (typeof TURN_STATUSES)[number];

export const turnAcceptedSchema = z.object({
  turn_id: id,
  subject_id: id,
  app_id: z.string(),
  status: z.string(),
  stream_url: z.string(),
  hitl_url: z.string(),
  audit_url: z.string(),
});
export type TurnAccepted = z.infer<typeof turnAcceptedSchema>;

export const turnSchema = z.object({
  turn_id: id,
  subject_id: id,
  app_id: z.string(),
  channel: z.string(),
  origin: z.string(),
  status: z.enum(TURN_STATUSES),
  error_code: z.string().nullable(),
  created_at: datetime,
  updated_at: datetime,
});
export type Turn = z.infer<typeof turnSchema>;
export const turnListSchema = z.object({ items: z.array(turnSchema) });

export const eventSchema = z.object({
  event_id: id,
  seq: z.number().int(),
  event_type: z.string(),
  timestamp: datetime,
  recorded_at: datetime,
  source_kind: z.string(),
  source_name: z.string(),
  correlation_id: id.nullable(),
  causation_id: id.nullable(),
  citations: z.array(citationSchema),
  payload: jsonObjectSchema,
  hash: z.string(),
  prev_hash: z.string(),
});
export type StoredEvent = z.infer<typeof eventSchema>;

export const subjectAuditSchema = z.object({
  subject_id: id,
  events: z.array(eventSchema),
  next_after_seq: z.number().int().nullable(),
  chain: z
    .object({ ok: z.boolean(), checked: z.number().int(), first_bad_seq: z.number().int().nullable() })
    .nullable(),
});
export type SubjectAudit = z.infer<typeof subjectAuditSchema>;

export const turnAuditSchema = z.object({ turn: turnSchema, events: z.array(eventSchema) });
export type TurnAudit = z.infer<typeof turnAuditSchema>;

export const hitlDecisionSchema = z.object({
  decision_id: z.string(),
  request_id: z.string(),
  kind: z.string(),
  summary: z.string(),
  options: z.array(z.string()),
  evidence: z.array(citationSchema),
});
export type HitlDecision = z.infer<typeof hitlDecisionSchema>;
export const hitlPendingSchema = z.object({
  turn_id: id,
  status: z.string(),
  pending: z.array(hitlDecisionSchema),
});
export const hitlResolvedSchema = z.object({
  turn_id: id,
  decision_id: z.string(),
  option: z.string(),
  status: z.string(),
  stream_url: z.string(),
});

export const reflectionSchema = z.object({
  reflection_id: id,
  subject_id: id,
  recorded_at: datetime,
  run_id: id.nullable(),
  report: jsonObjectSchema,
  citations: z.array(citationSchema),
});
export type Reflection = z.infer<typeof reflectionSchema>;
export const reflectionListSchema = z.object({ items: z.array(reflectionSchema) });

export const citationResolvedSchema = z.object({
  source: z.enum(CITATION_SOURCES),
  ref: z.string(),
  found: z.boolean(),
  event: eventSchema.nullish(),
  tool_call: z
    .object({
      tool_call_id: id,
      tool: z.string(),
      run_id: id,
      status: z.string(),
      error: z.string().nullable(),
      input: jsonObjectSchema,
      output: z.json().nullable(),
      started_at: datetime,
      finished_at: datetime,
    })
    .nullish(),
  document: z
    .object({
      uri: z.string(),
      app_id: z.string(),
      path: z.string(),
      version: z.string(),
      anchor: z.string().nullable(),
      content: z.string(),
      truncated: z.boolean(),
    })
    .nullish(),
});
export type CitationResolved = z.infer<typeof citationResolvedSchema>;

// ---------------------------------------------------------------------------- request bodies
export const contactInputSchema = z.object({
  channel: z.enum(CONTACT_CHANNELS),
  address: z
    .string()
    .trim()
    .regex(/^(whatsapp:)?\+?[0-9 ()\-.]{4,32}$/, "Use a phone number like +15555550100"),
});
export type ContactInput = z.infer<typeof contactInputSchema>;

export type SubjectCreateInput = {
  app_id: AppId;
  timezone: string;
  locale: string;
  profile: JsonObject;
  contacts: ContactInput[];
};
export type SubjectPatchInput = {
  profile?: JsonObject;
  contacts?: ContactInput[];
  expected_version?: number;
};

// ---------------------------------------------------------------------------- errors
export class ApiRequestError extends Error {
  override name = "ApiRequestError";

  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId: string | null,
    readonly retryAfterSeconds: number | null = null,
  ) {
    super(message);
  }

  get isAuth(): boolean {
    return this.status === 401;
  }
}

/** Convert a backend envelope (or anything else) into an `ApiRequestError`. */
export function toApiError(status: number, body: unknown, retryAfter: string | null): ApiRequestError {
  const parsed = errorEnvelopeSchema.safeParse(body);
  const retry = retryAfter && /^\d+$/.test(retryAfter) ? Number(retryAfter) : null;
  if (parsed.success) {
    const { code, message, request_id } = parsed.data.error;
    return new ApiRequestError(status, code, message, request_id, retry);
  }
  return new ApiRequestError(status, "http_error", "The request could not be completed.", null, retry);
}

async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    if (isHTTPError(error)) {
      throw toApiError(error.response.status, error.data, error.response.headers.get("retry-after"));
    }
    if (isKyError(error)) {
      throw new ApiRequestError(0, "network_error", "The service could not be reached.", null);
    }
    throw error;
  }
}

// ---------------------------------------------------------------------------- client
export const HTTP_DEFAULTS: Options = {
  timeout: 15_000,
  retry: { limit: 2, methods: ["get"], statusCodes: [408, 429, 502, 503, 504] },
  cache: "no-store",
};

export function createApiClient(http: KyInstance) {
  return {
    me: () => call(() => http.get("v1/auth/me").json(meSchema)),
    health: () => call(() => http.get("health").json(healthSchema)),

    listSubjects: (params: { appId?: AppId; cursor?: string; limit?: number } = {}) =>
      call(() =>
        http
          .get("v1/subjects", {
            searchParams: compact({ app_id: params.appId, cursor: params.cursor, limit: params.limit }),
          })
          .json(subjectListSchema),
      ),
    getSubject: (subjectId: string) =>
      call(() => http.get(`v1/subjects/${encodeURIComponent(subjectId)}`).json(subjectSchema)),
    createSubject: (body: SubjectCreateInput) =>
      call(() => http.post("v1/subjects", { json: body }).json(subjectSchema)),
    patchSubject: (subjectId: string, body: SubjectPatchInput) =>
      call(() =>
        http.patch(`v1/subjects/${encodeURIComponent(subjectId)}`, { json: body }).json(subjectSchema),
      ),

    listTurns: (subjectId: string, limit = 20) =>
      call(() =>
        http
          .get(`v1/subjects/${encodeURIComponent(subjectId)}/turns`, { searchParams: { limit } })
          .json(turnListSchema),
      ),
    startTurn: (
      app: AppId,
      subjectId: string,
      text: string,
      idempotencyKey: string,
      attachmentKind: "discharge_note" | null = null,
    ) =>
      call(() =>
        http
          .post(`v1/apps/${APP_ROUTE[app]}/subjects/${encodeURIComponent(subjectId)}/turns`, {
            json: attachmentKind ? { text, attachment_kind: attachmentKind } : { text },
            headers: { "Idempotency-Key": idempotencyKey },
          })
          .json(turnAcceptedSchema),
      ),
    turnAudit: (turnId: string) =>
      call(() => http.get(`v1/turns/${encodeURIComponent(turnId)}/audit`).json(turnAuditSchema)),

    getHitl: (turnId: string) =>
      call(() => http.get(`v1/turns/${encodeURIComponent(turnId)}/hitl`).json(hitlPendingSchema)),
    resolveHitl: (turnId: string, decisionId: string, body: { option: string; reason?: string }) =>
      call(() =>
        http
          .post(
            `v1/turns/${encodeURIComponent(turnId)}/hitl/${encodeURIComponent(decisionId)}/resolve`,
            { json: body },
          )
          .json(hitlResolvedSchema),
      ),

    listReflections: (subjectId: string, limit = 52) =>
      call(() =>
        http
          .get(`v1/subjects/${encodeURIComponent(subjectId)}/reflections`, { searchParams: { limit } })
          .json(reflectionListSchema),
      ),

    subjectAudit: (
      subjectId: string,
      params: { afterSeq?: number; limit?: number; tail?: number; eventTypes?: string[]; verifyChain?: boolean } = {},
    ) => {
      const search = new URLSearchParams();
      if (params.afterSeq !== undefined) search.set("after_seq", String(params.afterSeq));
      if (params.limit !== undefined) search.set("limit", String(params.limit));
      if (params.tail !== undefined) search.set("tail", String(params.tail));
      if (params.verifyChain) search.set("verify_chain", "true");
      for (const type of params.eventTypes ?? []) search.append("event_type", type);
      return call(() =>
        http
          .get(`v1/subjects/${encodeURIComponent(subjectId)}/audit`, { searchParams: search })
          .json(subjectAuditSchema),
      );
    },

    resolveCitation: (subjectId: string, source: CitationSource, ref: string) =>
      call(() =>
        http
          .get(`v1/subjects/${encodeURIComponent(subjectId)}/citations/resolve`, {
            searchParams: { source, ref },
          })
          .json(citationResolvedSchema),
      ),
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;

function compact(values: Record<string, string | number | undefined>): Record<string, string | number> {
  const out: Record<string, string | number> = {};
  for (const [key, value] of Object.entries(values)) if (value !== undefined) out[key] = value;
  return out;
}

/** The browser client. All calls go through the same-origin proxy. */
export const browserApi: ApiClient = createApiClient(ky.create({ ...HTTP_DEFAULTS, prefix: "/api/proxy" }));
