# MCP Hosts, Catalog Scaling, and Runtime Operations

This reference covers how tool definitions behave across MCP `2026-07-28`,
legacy `2025`-era clients, real-world host normalizers, prompt caches, and
large-catalog architectures. Exact provider-surface limits remain in
[`provider-matrix.md`](provider-matrix.md).

## Stateless MCP (`2026-07-28`) and stateful tools

MCP `2026-07-28` removed protocol-level sessions (SEP-2567 / SEP-2575) and
deprecated Roots (SEP-2577). Pass directories and files as explicit tool
parameters instead of relying on Roots.

When a tool requires cross-call state (e.g., a draft, cursor, or upload
session), mint an explicit server-side **handle** returned by a creation tool
and pass it back as an ordinary argument:

1. **A handle is a name, not a capability**: re-authorize the caller on every
   tool call that accepts the handle.
2. **Keep handles opaque**: unauthenticated servers should use a high-entropy
   UUIDv4 (never sequential integers or predictable slugs).
3. **State lifetime in the description**: tell the model how long the handle
   stays valid when creating it.
4. **Return recoverable expiry errors**: an expired handle returns
   `isError: true` explaining how to mint a fresh one (`C37` in
   [`conformance.md`](conformance.md)).

For dual-era servers supporting both `2026-07-28` and `2025-11-25`, clamp
`initialize` negotiation to `<= 2025-11-25` (or reject when the 2026 header is
set), require `params._meta["io.modelcontextprotocol/protocolVersion"]` and
`params._meta["io.modelcontextprotocol/clientCapabilities"]` on 2026 requests,
reject unknown protocol versions with JSON-RPC `-32022`, and return a bare `{}`
for legacy `ping` (official TS SDK `EmptyResultSchema` is strict).

**Mandatory `2026-07-28` discovery & list envelopes (`C41`)**: if a server
advertises `2026-07-28` in `server/discover` (`supportedVersions`,
`resultType: "complete"`, `cacheScope: "public"`), it **must** also include
`resultType: "complete"`, `ttlMs`, and `cacheScope: "private"` on stateless
`tools/list` responses. Omitting `resultType` silently passes `2025-11-25`
clients and unit tests while causing `100%` tool-discovery failure in strict
`2026-07-28` clients.

## Profile disclosure, hidden-tool gating & framing

- **Enforce hidden-tool membership on `tools/call` (`C42`)**: hiding tools from
  `tools/list` via a profile or tool-group filter (for example, `agent` vs
  `full`) is **not** access control. Validate `tools/call` against the active
  filtered catalog before schema validation or dispatch, return an authorization
  or unknown-tool denial for hidden tools, and restrict `did_you_mean`
  suggestions strictly to currently enabled tools.
- **Incremental multi-frame cap**: when framing stdio JSON-RPC streams, parse
  buffered chunks incrementally and enforce `maxFrameBytes` per frame — never
  reject an entire multi-frame chunk whose combined byte length exceeds the
  single-frame limit.

## `outputSchema` and `structuredContent`

- Pair `outputSchema` with `structuredContent` when clients benefit from typed
  output (for example, generating typed Code Mode stubs upfront).
- Provide a compact `TextContent` fallback for compatibility, while noting that
  duplicating full `structuredContent` JSON inside `TextContent` doubles result
  size for hosts that ingest both.
- In MCP `2026-07-28` (SEP-2106), `outputSchema` may use any root (array or
  scalar). Note that FastMCP's legacy `2025`-era wrapping encloses non-object
  roots in `{ "result": ... }`; avoid root `$id` or `$recursiveRef` if you
  target legacy wrappers.
- Watch `tools/list` size: verbose `outputSchema` can dominate catalog payload
  bytes. Enforce catalog-wide budgets per protocol/mode (see `C35` in
  [`conformance.md`](conformance.md)).
- **No audit echo**: keep internal audit logs and inner-call evidence in
  `structuredContent` or telemetry rather than copying them into model-visible
  `TextContent`; include error evidence only on failures.

## Prompt-cache and serialization stability

Tool definitions and schemas sit in the cached static prefix of every turn.

- Emit **canonical, deterministic JSON key ordering** and deterministic
  `tools/list` ordering across requests.
- Do **not** add, remove, or mutate tool schemas mid-session; doing so wipes
  the cached prefix.
- Treat deferred/lazy loading as a deliberate cache-miss tradeoff unless the
  provider supports cache-preserving retrieval (e.g., Gemini API Tool Retrieval
  [preview, `v1beta`, Interactions API] or OpenAI `allowed_tools`).
- **Gateway routing vs sticky KV caches**: quality-based per-turn routers (such
  as [OpenRouter Auto Exacto](https://openrouter.ai/docs/guides/routing/auto-exacto))
  can override sticky provider routing mid-session and trigger KV cache misses
  on large tool prefixes. For large static catalogs where cache hit rate
  dominates, opt into sticky price routing (`provider.sort: "price"` /
  `:floor`); if you need both quality routing and low cold-start cost, shrink
  the static prefix with `defer_loading: true` (details in
  [`provider-matrix.md`](provider-matrix.md)).

## Scaling catalogs: `defer_loading`, `input_examples`, and Code Mode

- **Dynamic loading (`defer_loading` / `tool_search`)**: keep 3–5 hot tools
  non-deferred; use clear `service_verb_noun` names and concise descriptions so
  regex/BM25 retrieval finds deferred tools.
  - On OpenAI, group deferred tools in small namespaces (see
    [`provider-matrix.md`](provider-matrix.md)) so individual schemas stay hidden.
  - On Anthropic, deferred definitions must still be sent on every request
    (expanded server-side via `tool_reference` blocks); keep the search tool
    non-deferred and never put `cache_control` on a deferred tool (returns 400).
- **`input_examples`**: 1–3 schema-valid examples showing optional-field omission
  and formatting help complex tools. Validate examples locally because some APIs
  skip validation when `pattern` is present.
- **Code Mode / Programmatic Tool Calling (PTC)**: exposing typed stubs in a
  sandbox can cut round-trips and raw JSON bloat for large catalogs, fan-out,
  and filtering. **Permission invariant**: inner tool calls inside a generated
  script must still pass through deny/ask rules and hooks under their **real
  tool names** — efficiency comes from changing how the agent talks to tools,
  not from trusting it more. Treat Code Mode as a measured architectural choice
  (requires sandbox isolation; check target compatibility in
  [`provider-matrix.md`](provider-matrix.md)).

## Choosing the surface: MCP vs CLI vs Code Mode

- **Stateful REPL vs stateless calls** is the real axis, not MCP vs CLI. CLIs
  win when paired with a persistent-state shell/filesystem and bulk local files,
  but are lossy (cannot enumerate operations or dangerous actions without
  running them) and require a full sandbox. MCP provides an indexable catalog,
  typed outputs, and consistent auth.
- **Team/governance threshold**: solo workflows can rely on CLI + API keys;
  multi-user teams need per-caller permissions, revocation, and auditability
  (MCP).
- **Catalog-size calibration**: a few dozen tools should usually be loaded
  directly — search/gateway machinery pays off at hundreds or thousands of
  tools. Tool count itself is a selection-accuracy lever: prune unused tools and
  consider splitting or scoping around ~10 overlapping tools.
- **Skills over MCP**: tools and descriptions declare *what* a server can do;
  pair them with versioned, lazily loaded skills/playbooks for *how* to run
  multi-step workflows end-to-end.

## Long-running and async tools

- **MCP Tasks extension (`io.modelcontextprotocol/tasks`, SEP-2663)**: for
  operations that outlive a single request, return a task handle and support
  polling via `tasks/get` and input updates via `tasks/update`.
- **OpenAI async tool calling (`async: true`)**: results arrive later and are
  correlated by `call_id`. State in the tool description that completion is
  asynchronous, attach idempotency keys to mutations, and return stable
  correlation identifiers.
- **Multi-round-trip requests (MRTR, SEP-2322)**: return
  `resultType: "input_required"` with `inputRequests` and optional
  `requestState` (replacing legacy elicitation); the client retries with a
  **new** JSON-RPC `id`. Always handle headless/CI cancellation or timeout with
  a safe fallback (`C36` in [`conformance.md`](conformance.md)).

## Real-world MCP host quirks

- Keep normalized `inputSchema` below the Codex compaction threshold recorded in
  [`provider-matrix.md`](provider-matrix.md) (`C34`), above which hosts such as
  `openai/codex` silently strip all parameter descriptions (including inside
  `$defs`), drop `$defs`/`$ref`, and collapse deeply nested nodes without
  diagnostics. Even below that threshold, live wire inspection shows
  `openai/codex` emits namespaced MCP tools with `strict: false` and strips
  bounds keywords (`minimum`/`maximum`/`minLength`), so server-side Layer-4
  validation (`C27`) remains mandatory.
- Keep `oneOf`/`anyOf` branches free of type constraints when possible: hoist
  `properties` to the root and use branches only for presence exclusivity
  (`required`).
- Avoid remote `$ref`, `#/components/schemas/...`, and bare boolean schemas
  (`true`/`false`).
- **`x-mcp-header` (MCP `2026-07-28`, SEP-2243)**:
  - Annotate only primitive `string`, `integer` (within `±(2^53 - 1)`), or
    `boolean` fields — never `number`, never secrets or PII.
  - The header is transmitted as `Mcp-Param-{name}`, the property must be
    statically reachable from the root, and values must be unique ignoring case.
  - An invalid annotation causes conforming clients to exclude the entire tool;
    stdio clients may ignore it.
