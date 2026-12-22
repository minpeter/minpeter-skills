# Authoring Guide: Names, Descriptions, Parameters, Outputs, and Errors

Schema compilation determines whether a provider accepts a tool. Authoring
determines whether the model selects it, fills it correctly, and recovers after
failure. Treat names and descriptions as behavior-affecting artifacts and test
them like code.

For MCP-specific hosting, catalog scaling (`defer_loading`, Code Mode, prompt
caching), and host quirks, see [`mcp-hosts.md`](mcp-hosts.md). For security
hardening, see [`security.md`](security.md).

## Names

Use a self-describing action and resource:

- `get_user_profile`, not `fetch`
- `github_list_pull_requests`, not `process_data`
- `calendar_find_availability`, not `find`

House rules:

- Prefer `^[a-zA-Z0-9_-]{1,64}$` unless every target profile permits more.
- Prefer underscores when targeting providers that discourage punctuation.
- Namespace by service when catalogs overlap.
- Keep a deployed name stable. A semantic behavior change gets a new tool name
  or versioned contract.

## Tool description as a selection contract

Write the description in this order:

1. **What it does**: one concrete sentence.
2. **When to use it**: user intents and triggering situations.
3. **When not to use it, plus the alternative**: the boundary against adjacent
   tools.
4. **What it returns**: the data and identifiers the model can use next.
5. **Material caveats**: scope, freshness, permissions, async completion, or
   side effects.

Example:

```text
Search saved contacts by name, email, company, or domain. Use this before
sending email or creating a calendar invitation when the recipient is not
already resolved to an address. Do not use it to search the public web; use the
web-search tool instead. Returns stable contact identifiers and available email
addresses. Results may be incomplete when directory access is restricted.
```

The highest-value sentence for overlapping tools is usually the explicit
"do not use for X; use Y" boundary.

### Length and style

- Simple tools usually need three or four information-dense sentences.
- **Write for selection, not documentation**: treat `name + description`
  (~100-token target) as the routing index the model reasons over. Keep
  multi-step playbooks out of tool descriptions; ship them in a lazily loaded
  skill or on-demand resource instead.
- **Unhobble as models improve**: periodically prune obsolete scaffolding,
  rigid step-by-step numbering, and uppercase boosters (`IMPORTANT`, `MUST`,
  `CRITICAL`) that no longer improve evals.
- Exclude backend trivia (HTTP methods, internal table names, library versions)
  unless it changes correct use.
- Re-run evaluations after wording edits; description changes can shift
  selection behavior.

## Parameter descriptions and patterns

One line should communicate meaning, representation, units, and one example when
useful:

```text
"symbol": "Exchange ticker symbol, for example AAPL."
"window_start": "Inclusive ISO 8601 timestamp with UTC offset, for example 2026-12-18T09:00:00+09:00."
"organizer_tz": "IANA time zone, for example Asia/Seoul."
"radius_m": "Search radius in metres, greater than 0."
```

Core rules:

- Mirror exact schema field names in instructions and examples.
- Keep `required` semantically honest. Never require a value merely because one
  strict target requires all wire properties; that is an adapter concern.
- Record application defaults in the source contract. JSON Schema `default` is
  generally an annotation rather than automatic value insertion.
- Use enums only for genuinely closed, stable sets. High-cardinality or evolving
  vocabularies belong in a lookup tool or validated string.
- Never tell a model that `null` means omitted unless the adapter declares the
  null-sentinel decoder and the source field is non-nullable.

### Common interface patterns

- **Pagination**: prefer opaque server-minted cursors over numeric offsets
  (which drift under concurrent writes). Model `next_cursor` explicitly:
  either `required` nullable (`string | null`, where `null` means end of list)
  or optional non-nullable (omitted means end of list) — never mix both.
- **Partial success / batch results**: return an array of per-item `{ id, ok,
  result?, error? }` records plus a summary count. Set `isError: true` only when
  the entire batch fails (e.g., auth or validation), not when 1 of 10 items is
  not found.
- **Idempotency keys**: for mutating or async tools, accept a caller-generated
  opaque string `idempotency_key` (e.g., UUIDv4) scoped to the operation and
  caller; document the retention window and what happens on payload mismatch.
- **Discriminated unions**: Zod `discriminatedUnion` and Pydantic
  `Field(discriminator=...)` emit `oneOf` + `const` tags. Lower per target
  (Anthropic omits `oneOf`; Gemini treats `oneOf` as `anyOf`) and record a
  fidelity grade (`C38` in [`conformance.md`](conformance.md)).
- **i18n and enums**: prefer stable ASCII enum codes with localized labels in
  the description (e.g., `"open"` rather than localized display strings), apply
  NFC/NFKC normalization where user text is matched, and watch provider
  case-insensitive enum caveats.
- **Money and decimals**: represent currency amounts as **integer minor units**
  (e.g., cents/won with explicit unit in field name or description, such as
  `amount_krw`) or **decimal strings** (`"19.99"` with an explicit `currency`
  field) — never unscaled floating-point `number` when exactness matters.
- **Large binaries and multimodal media**: avoid passing raw base64 blobs
  inside JSON tool arguments (bloats context and trips host compaction budgets
  like `C34`). For single-tenant/local workflows, accept content-addressed
  handles (`ref://<sha256>` from a documented upload endpoint with bounded TTL)
  or validated `https://` URLs / MCP `ResourceLink` / `ImageContent`. For
  multi-tenant servers, mint opaque caller-scoped handles and re-authorize on
  every call (`C37`, never expose guessable cross-tenant hashes). Enforce strict
  size caps in the runtime validator.
- **Non-JSON (freeform / CFG) tools**: when arguments are raw code, SQL, or a
  DSL where JSON escaping hurts accuracy, consider a provider's custom/freeform
  tool constrained by a Lark or regex grammar (e.g., OpenAI `custom` tools).
  The four-layer model still applies: the grammar is the source contract and
  your parser is the runtime validator.
- **Closed-schema parity guard**: when tightening an existing tool with
  `additionalProperties: false` or compacting a wide schema below host budgets
  (`C34`), audit **every** field and union shape accepted by the underlying
  executor (for example, batch/flow step fields or tuple `[x, y]` vs object
  `{x, y}` coordinates). If a strict wire profile cannot express a polymorphic
  branch cleanly or exceeds the 5,000B budget, project to a canonical wire shape
  with explicit diagnostics while preserving the full union in the Layer-4
  runtime validator.
- **Blank/null no-arg tolerance**: some models and harnesses send
  `arguments: null` or `""` for zero-argument tools; normalize both to `{}`
  before validation only when the tool has zero required fields.
- **Multi-mode safety guards**: when a tool exposes `dry_run`, `max_credits`,
  or spend/rate limits alongside a `mode` selector, enforce those guards across
  **every** mode branch — never let one branch skip `dry_run` and execute a
  real billed mutation.

## Concrete transformation examples (Before → After)

### 1. Optional enum + required nullable sibling → OpenAI strict (`reversible`)

Source contract (`status` is optional non-nullable; `note` is required nullable):

```json
{
  "type": "object",
  "properties": {
    "status": { "type": "string", "enum": ["open", "closed"] },
    "note": { "type": ["string", "null"] }
  },
  "required": ["note"],
  "additionalProperties": false
}
```

Compiled OpenAI strict wire schema (both `type` **and** `enum` include `null` on
`status`; decoder applies **only** to `/status`, leaving `/note` untouched):

```json
{
  "wireSchema": {
    "type": "object",
    "properties": {
      "status": { "type": ["string", "null"], "enum": ["open", "closed", null] },
      "note": { "type": ["string", "null"] }
    },
    "required": ["status", "note"],
    "additionalProperties": false
  },
  "decoder": {
    "kind": "field-rules",
    "rules": [{ "path": "/status", "op": "null-sentinel-to-missing" }]
  }
}
```

### 2. Discriminated union (`oneOf` + `const`) → Anthropic strict (`C38`)

Keep the tool root as an object (Invariant 2 / `C14`) and place the
discriminated union under a named property (`source`):

```json
{
  "wireSchema": {
    "type": "object",
    "properties": {
      "source": {
        "anyOf": [
          {
            "type": "object",
            "properties": { "kind": { "const": "url" }, "url": { "type": "string" } },
            "required": ["kind", "url"],
            "additionalProperties": false
          },
          {
            "type": "object",
            "properties": { "kind": { "const": "ref" }, "ref_id": { "type": "string" } },
            "required": ["kind", "ref_id"],
            "additionalProperties": false
          }
        ]
      }
    },
    "required": ["source"],
    "additionalProperties": false
  },
  "diagnostics": [
    {
      "path": "/source",
      "code": "ONEOF_LOWERED_TO_ANYOF",
      "fidelity": "exact",
      "enforcement": "grammar",
      "distinction_lost": false,
      "message": "Disjoint const-tagged oneOf lowered to anyOf for Anthropic strict.",
      "action": "Enforce branch exclusivity in runtime validator if tags ever overlap."
    }
  ]
}
```

### 3. MCP `structuredContent` + compact `TextContent` (No audit echo)

Every field that can be `null` at runtime (for example `url` if upstream media
resolution fails) must be declared nullable (`["string", "null"]`) in
`outputSchema` so strict MCP SDK validators never reject valid responses:

```json
{
  "content": [
    { "type": "text", "text": "Created crop mediaId=493a403f (top=0.1, left=0.15, bottom=0.9, right=0.85)." }
  ],
  "structuredContent": {
    "mediaId": "493a403f-eb2d-4bad-bd20-a1d5a4fbf4b4",
    "sourceMediaId": "90ffb653-53e6-4ba5-b0a8-9e94ad983ba5",
    "url": "https://flow-content.google/image/493a403f",
    "bounds": { "top": 0.1, "left": 0.15, "bottom": 0.9, "right": 0.85 }
  }
}
```

## Outputs

A good tool result gives the model enough information for the next step without
returning an unbounded dump.

- Return stable semantic IDs next to human-readable labels.
- Return units, time zones, and freshness timestamps where they affect meaning.
- Paginate or truncate large results and report truncation explicitly.
- Offer a `concise` versus `detailed` mode only when the distinction is stable
  and useful.
- Do not expose secrets, raw database records, internal stack traces, internal
  table/endpoint names, or fields the model does not need.
- Expose lengthy formatting specs or domain glossaries as an **on-demand
  reference resource** rather than cramming them into tool descriptions.

## Schema generators (Standard JSON Schema, Zod v4, Pydantic v2)

Pin the generator version, serialization options, and SDK version together:

- **Standard JSON Schema (`StandardJSONSchemaV1`)**: in TypeScript, prefer the
  library-neutral `~standard.jsonSchema.input({ target })` interface (selecting
  `input` vs `output` and an explicit target such as `"draft-2020-12"`,
  `"draft-07"`, or `"openapi-3.0"`) rather than coupling adapters to one
  validator library.
- **Zod v4 (`z.toJSONSchema()`)**: defaults to **`io: "output"`**, which marks
  `.default("x")` fields as `required`. Explicitly select `io: "input"` for
  tool inputs (and test `.default()` behavior). Note that plain `z.object()`
  omits `additionalProperties: false` under `io: "input"` — use
  `z.strictObject()` or close objects recursively in your adapter. Avoid
  `.pipe()` / `.transform()` / codecs in strict schemas (`io: "input"` silently
  drops downstream constraints). `z.record(z.string(), T)` and `z.looseObject()`
  emit open-object shapes rejected by strict targets.
- **Pydantic v2 (`model_json_schema()`)**: use `mode="validation"` for tool
  inputs. `additionalProperties: false` is **omitted by default** — set
  `ConfigDict(extra="forbid")` on **every** model including nested models (a
  parent config does not close nested models). `Optional[T]` emits
  `anyOf: [T, { "type": "null" }]`.

## Errors are part of the contract

Separate three classes:

1. **Protocol or schema errors**: malformed request envelope, unknown tool, or
   invalid wire schema (`-32602` in MCP). These are integration defects.
2. **Mid-call input or approval requests (MRTR, SEP-2322)**: return
   `resultType: "input_required"` with `inputRequests` and optional
   `requestState`; the client retries with a **new** JSON-RPC `id`.
3. **Execution errors**: invalid business value, missing authorization, upstream
   failure, rate limit, or timeout (`isError: true` in MCP, exempt from
   `outputSchema` validation). These guide model recovery.

A model-visible execution error should be structured and actionable:

```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "window_start must be earlier than window_end.",
    "retryable": false,
    "fixable": true,
    "retry_hint": "Swap the timestamps or ask the user for a corrected range."
  }
}
```

Use a small stable code set: `VALIDATION_ERROR`, `NOT_FOUND`,
`AUTH_SCOPE_DENIED`, `RATE_LIMITED`, `CONFLICT`, `UPSTREAM_TIMEOUT`,
`UPSTREAM_UNAVAILABLE`, `INTERNAL_ERROR`.

- Distinguish **`retryable`** (transient backend/rate-limit failure where
  re-sending the *same* idempotent arguments after backoff is safe) from
  **`fixable`** (caller/input error such as `VALIDATION_ERROR` where the model
  must change arguments per `retry_hint` rather than blind-retrying). Never mark
  transient backend/timeout failures as non-retryable `INTERNAL_ERROR`.
- **Ambiguous mutation timeouts**: a timeout on a mutating operation (tap,
  write, delete, payment) has an unknown side-effect state — mark it
  `retryable: false` with an explicit ambiguous outcome field (`outcome:
  "ambiguous"`) rather than `retryable: true`.
- For validation and prerequisite failures, enumerate allowed values,
  did-you-mean parameter suggestions, or the exact recovery command (never just
  "field is required", which triggers blind guessing loops).
- Truncate echoed untrusted input in error messages (e.g., <=40 chars) and
  strip control sequences.

## Testing toolchain

- **Deterministic catalog linter**: run [`../scripts/lint_tool_schemas.py`](../scripts/lint_tool_schemas.py)
  in CI against exported `tools/list` or tool-definition JSON to enforce C01,
  C04, C06, C19, C30 (ANSI/bidi control chars), C33, C34 (Codex 5,000B
  compaction budget), and C35 (catalog + `instructions` budget and
  `--check-canonical` ordering) without external dependencies. Pass
  `--samples <file.json>` to validate recorded runtime responses against each
  tool's `outputSchema`.
- **Golden wire-schema snapshots**: compile every tool against every target
  profile and diff byte-identical snapshots in CI (`C31` in
  [`conformance.md`](conformance.md)).
- **Live multi-harness model evals**: run paired `Before -> Candidate` real-model
  tasks across `2025-11-25` and `2026-07-28` MCP hosts using
  [`../scripts/mcp_telemetry_proxy.py`](../scripts/mcp_telemetry_proxy.py) and
  [`live-evals.md`](live-evals.md) to catch protocol divergence, compaction
  regressions, and error-recovery loops that static checks miss.

## Schema evolution

- Additive compatible change: add an optional source field.
- New required source field: version the contract or provide a migration; do
  not silently break existing callers.
- Meaning change: create a new tool name or explicit version.
- Adapter, description, model, API, or SDK change: re-run conformance cases and
  tool evaluations.
