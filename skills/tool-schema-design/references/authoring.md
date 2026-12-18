# Authoring Guide: Names, Descriptions, Parameters, Outputs, and Errors

Schema compilation determines whether a provider accepts a tool. Authoring
determines whether the model selects it, fills it correctly, and recovers after
failure. Treat names and descriptions as behavior-affecting artifacts and test
them like code.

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
- Evaluate prefix and suffix variants instead of assuming one naming order wins
  across models.

## Tool description as a selection contract

Write the description in this order:

1. **What it does**: one concrete sentence.
2. **When to use it**: user intents and triggering situations.
3. **When not to use it, plus the alternative**: the boundary against adjacent
   tools.
4. **What it returns**: the data and identifiers the model can use next.
5. **Material caveats**: scope, freshness, permissions, or side effects.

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
- Stay within the smallest description limit of the selected targets.
- Write for the model that must choose and call the tool, not for the engineer
  reading implementation details.
- Exclude backend trivia such as HTTP methods, library versions, or internal
  endpoint names unless that fact changes correct use.
- Use declarative prose. Avoid vague words such as "process", "handle", or
  "data" when a concrete verb and object exist.
- Include a micro-example only when it disambiguates format or intent.
- **Write for selection, not documentation**: treat `name + description` (~100 tokens target) as the routing index the model reasons over. Keep multi-step playbooks out of tool descriptions; ship them in a lazily loaded skill or resource instead.
- **Unhobble as models improve**: periodically prune obsolete scaffolding, rigid step-by-step numbering, and uppercase boosters (`IMPORTANT`, `MUST`, `CRITICAL`) that no longer improve evals.
- Re-run evaluations after punctuation and wording edits; description changes
  can change selection behavior.

## Parameter descriptions

One line should communicate meaning, representation, units, and one example when
useful:

```text
"symbol": "Exchange ticker symbol, for example AAPL."
"window_start": "Inclusive ISO 8601 timestamp with UTC offset, for example 2026-08-05T09:00:00+09:00."
"organizer_tz": "IANA time zone, for example Asia/Seoul."
"radius_m": "Search radius in metres, greater than 0."
```

Rules:

- Mirror exact schema field names in system instructions and examples.
- Keep `required` semantically honest. Do not require a value merely because a
  strict target requires all wire properties; that is an adapter concern.
- Record application defaults in the source contract. Whether `default` is sent
  on the wire is a target decision, and JSON Schema defaults are generally
  annotations rather than automatic value insertion.
- Put units and time-zone expectations in both the source validator and the
  description.
- Use enums only for genuinely closed and stable sets. High-cardinality or
  evolving vocabularies belong in a lookup tool or validated string.
- Do not describe tautological fields such as two mathematical operands named
  `a` and `b` unless additional meaning exists.

## Requiredness and nullability in prose

Descriptions do not repair an incorrect schema. Use prose only to clarify the
business meaning after the source contract distinguishes:

- omitted: the caller did not supply the field
- explicit null: the caller supplied "no value"
- value: the caller supplied a concrete value

Never tell a model that null means omitted unless the adapter also declares the
null-sentinel decoder and the source field is non-nullable.

## Outputs

A good tool result gives the model enough information for the next step without
returning an unbounded dump.

- Return stable semantic IDs next to human-readable labels.
- Return units, time zones, and freshness timestamps where they affect meaning.
- Paginate or truncate large results and report that truncation explicitly.
- Offer a `concise` versus `detailed` mode only when the distinction is stable
  and useful.
- For MCP, use `outputSchema` and `structuredContent` when clients benefit from
  typed output; provide the required text representation for compatibility.
  Watch payload size: verbose `outputSchema` can dominate `tools/list` (over 60%
  in some real servers), and duplicating `structuredContent` as serialized JSON
  inside `TextContent` doubles result size — keep both compact.
- In MCP `2026-07-28` (SEP-2106), `outputSchema` may use any root (array or
  scalar), while `2025`-era SDKs wrap non-object roots in `{ "result": ... }`.
  Avoid root `$id` or `$recursiveRef` so schemas survive legacy wrapping.
- Do not expose secrets, raw database records, internal stack traces, internal
  table/endpoint names, or fields the model does not need.
- **No audit echo**: keep audit logs, traces, and inner-call evidence in
  `structuredContent` or telemetry rather than copying them into model-visible
  `TextContent`; include error evidence only on failures.
- **PII redaction after risk scoring**: when returning untrusted prose
  (e.g., user-generated listings or messages), redact phone numbers, emails, and
  account numbers *after* domain risk classification runs, taking care not to
  corrupt URLs, ISO dates (`YYYY-MM-DD`), or prices.
- **Out-of-band file handles**: exchange large or full-fidelity files via
  short-lived signed URLs rather than inlining raw file bytes into the context
  window.
- **On-demand reference resources**: instead of stuffing lengthy formatting
  specs or domain glossaries into tool descriptions, expose a dedicated MCP
  resource and instruct callers to fetch it only when needed.

## Scaling catalogs: `defer_loading`, `input_examples`, and Code Mode

- **Dynamic loading (`defer_loading` / `tool_search`)**: keep 3–5 hot tools
  non-deferred; use clear `service_verb_noun` names and concise descriptions so
  regex/BM25 retrieval finds deferred tools. On OpenAI, group deferred tools in
  namespaces (<10 functions) so individual schemas stay hidden; on Anthropic,
  do not put `cache_control` on deferred tools and keep the search tool itself
  non-deferred.
- **`input_examples`**: 1–3 schema-valid examples showing optional-field omission
  and formatting help complex tools (~100–200 input tokens each on Anthropic).
  Validate examples locally because some APIs skip validation when `pattern` is
  present.
- **Code Mode / Programmatic Tool Calling (PTC)**: exposing typed stubs in a
  sandbox can cut round-trips and raw JSON bloat for large catalogs, fan-out,
  and filtering. Declaring `outputSchema` alongside `inputSchema` lets clients
  generate typed stubs upfront (turning enums into TypeScript literal unions)
  and consume `structuredContent` directly. **Permission invariant**: inner tool
  calls inside a generated script must still pass through deny/ask rules and
  hooks under their real tool names — efficiency comes from changing how the
  agent talks to tools, not from trusting it more. Treat Code Mode as a measured
  architectural choice, not a default: it requires sandbox isolation, conflicts
  with `strict: true` on Anthropic, and can underperform simple CLI/tool calls
  on small catalogs or certain models.
- **MCP vs CLI vs Code Mode & catalog sizing**:
  - **Stateful REPL vs stateless calls** is the real axis, not MCP vs CLI. CLIs
    win when paired with a persistent-state shell/filesystem and bulk local
    files, but are lossy (cannot enumerate operations or dangerous actions
    without running them) and require a full sandbox. MCP provides an indexable
    catalog, typed outputs, and consistent auth.
  - **Team/governance threshold**: solo workflows can rely on CLI + API keys;
    multi-user teams need per-caller permissions, revocation, and auditability
    (MCP).
  - **Catalog-size calibration**: a few dozen tools should usually be loaded
    directly — search/gateway machinery pays off at hundreds or thousands of
    tools. Tool count itself is a selection-accuracy lever: prune unused tools
    and consider splitting or scoping around **~10 overlapping tools**.
  - **Skills over MCP**: tools and descriptions declare *what* a server can do;
    pair them with versioned, lazily loaded skills/playbooks for *how* to run
    multi-step workflows end-to-end.
- **Prompt-cache & serialization stability**: tool definitions and schemas sit
  in the cached static prefix. Emit canonical, deterministic JSON key ordering
  across requests and avoid adding, removing, or mutating tool schemas
  mid-session (which invalidates the entire cached prefix). Treat deferred/lazy
  loading as a deliberate cache-miss tradeoff unless the provider supports
  cache-preserving retrieval (e.g., Gemini Tool Retrieval or OpenAI
  `allowed_tools`).
- **Real-world MCP host quirks**:
  - Keep normalized `inputSchema` under **5,000 bytes** when targeting hosts
    like OpenAI Codex (`codex-rs`), which silently strips `description`, drops
    `$defs`/`$ref`, and collapses depth >=3 nodes above that threshold.
  - Keep `oneOf`/`anyOf` branches free of type constraints when possible: hoist
    `properties` to the root and use branches only for presence exclusivity
    (`required`).
  - Avoid remote `$ref`, `#/components/schemas/...`, and bare boolean schemas
    (`true`/`false`).
  - Only annotate `x-mcp-header` (MCP `2026-07-28`, SEP-2243) on primitive
    `string`/`integer`/`boolean` fields (never `number`, never secrets/PII); an
    invalid annotation causes conforming clients to exclude the entire tool.

## Schema generators (Zod v4 and Pydantic v2)

Pin the generator version, serialization options, and SDK version together:

- **Zod v4 (`z.toJSONSchema()`)**: defaults to **`io: "output"`**, which marks
  `.default("x")` fields as `required`. Explicitly select `io: "input"` for
  tool inputs (and test `.default()` behavior). Avoid `.pipe()` /
  `.transform()` / codecs in strict schemas (`io: "input"` silently drops
  downstream constraints; `openai-node` strict helpers can reject output-side
  pipes). `z.record(z.string(), T)` emits `propertyNames` + schema-valued
  `additionalProperties` and `z.looseObject()` emits `additionalProperties: {}`,
  both rejected by strict targets.
- **Pydantic v2 (`model_json_schema()`)**: use `mode="validation"` for tool
  inputs. `additionalProperties: false` is **omitted by default** — set
  `ConfigDict(extra="forbid")` on **every** model including nested models (a
  parent config does not close nested models). `Optional[T]` emits
  `anyOf: [T, { "type": "null" }]`. Note `openai-python`'s
  `to_strict_json_schema` does not add nullability to non-nullable fields with
  defaults (`T = 1` becomes required non-nullable).

## Errors are part of the contract

Separate three classes:

1. **Protocol or schema errors**: malformed request envelope, unknown tool, or
   invalid wire schema (`-32602` in MCP). These are integration defects.
2. **Mid-call input or approval requests**: in MCP `2026-07-28` (SEP-2322), return
   `resultType: "input_required"` with `inputRequests` and optional
   `requestState`; the client retries with a **new** JSON-RPC `id`.
3. **Execution errors**: invalid business value, missing authorization, upstream
   failure, rate limit, or timeout (`isError: true` in MCP, exempt from
   `outputSchema` validation). These can often guide model recovery.

A model-visible execution error should be structured and actionable:

```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "window_start must be earlier than window_end.",
    "retryable": true,
    "retry_hint": "Swap the timestamps or ask the user for a corrected range."
  }
}
```

Use a small stable code set, for example:

- `VALIDATION_ERROR`
- `NOT_FOUND`
- `AUTH_SCOPE_DENIED`
- `RATE_LIMITED`
- `CONFLICT`
- `UPSTREAM_TIMEOUT`
- `UPSTREAM_UNAVAILABLE`

`retryable` means an automated retry can be safe after following the hint. It
must not be set merely because the model could try again. For validation and
prerequisite failures, enumerate allowed values or the exact recovery command
(never just "format is required", which triggers blind guessing loops). Mutating
tools also need idempotency protection.

### Interaction & feedback patterns

- **Elicitation (human-form UI) & headless fallback**: MCP elicitation renders
  a tool's JSON Schema as an interactive form, so one schema serves both the LLM
  and human UI. In headless or CI runs nobody fills the form; handle cancel and
  timeout with a safe default instead of hanging.
- **Agent feedback loop (`submit_feedback` + `intent`/`rationale`)**: consider
  exposing a standalone feedback tool so agents can report unclear docs, broken
  behavior, or proposed fixes (routed to a human-gated queue). Pairing calls
  with an optional `intent` or `rationale` argument gives maintainers context on
  what the agent was trying to accomplish when triage runs.
- **Simulated batch approval**: for high-volume gated actions, consider
  simulating the outcome so the agent can continue working and queuing real
  mutations for batch human approval rather than auto-approving or blocking on
  every call.

## Anti-patterns

- **God tool**: `do_database_op(action, table, data)` spans unrelated tasks and
  lets the model combine the right operation with the wrong resource.
- **Endpoint explosion**: one tool per backend endpoint makes selection harder.
  Split and consolidate by natural user workflow, not by service internals.
- **Description as docstring**: "GET /api/v2/weather. Returns JSON." does not
  teach selection or argument filling.
- **Everything is a string**: `"count": "five"` and `"active": "yes"` should
  use integer and boolean types.
- **Silent failure**: returning `null` or `{}` on error invites fabrication.
- **Required-by-wire leakage**: changing a semantically optional source field to
  required only because one provider's strict mode requires it.
- **Description-only validation**: stating "must be positive" without retaining
  the constraint in the source validator.
- **Raw traceback**: reveals internals and gives the model no stable recovery
  instruction.

## Schema evolution

- Additive compatible change: add an optional source field.
- New required source field: version the contract or provide an application
  migration; do not silently break existing callers.
- Meaning change: create a new tool name or explicit version.
- Adapter change: re-run every target conformance case and compare diagnostics.
- Description change: re-run tool-selection and argument-filling evaluations.
- Model, API, or SDK change: invalidate prior compatibility evidence until the
  target profile is tested again.
