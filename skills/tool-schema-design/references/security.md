# Security for Tool Definitions and Execution

Treat every tool call as an untrusted remote procedure call and every remote
tool definition as untrusted input.

## Tool calls as untrusted RPCs

- Validate arguments against the **semantic source contract** before handler
  execution (`additionalProperties: false`, required non-null, strict integer
  and numeric/string/array bounds, enums).
- Authenticate and authorize independently of schema validity.
- Make mutations idempotent or require an idempotency key; distinguish timeout
  from confirmed failure.
- Rate-limit by caller and operation.
- Redact secrets from prompts, schemas, logs, and errors. Never place PHI or
  secrets in schema names, `enum`, `const`, or `pattern` (providers may cache
  compiled grammars; see [`provider-matrix.md`](provider-matrix.md)).
- Log target profile, wire schema hash, model, diagnostics, tool choice, and
  validation result for incident analysis.

## Untrusted remote tool definitions (MCP poisoning & rug pulls)

Per OWASP MCP Security guidance, treat the **entire** remote tool definition —
`name`, `description`, parameter names and descriptions, `enum` values, `title`,
`outputSchema`, `annotations`, `server/discover` `instructions`, and error
messages — as untrusted input (`C30` in [`conformance.md`](conformance.md)).

Text sanitization or filtering alone cannot establish safety:

1. **Pin the full definition hash (TOFU)**: hash canonical JSON over `name`,
   `title`, `description`, `inputSchema`, `outputSchema`, and `annotations`
   together. Any change — including flipping `readOnlyHint` or `destructiveHint`
   without editing prose — must trigger re-approval (`C32`).
2. **Never trust remote annotations for auto-approval**: enforce policy and user
   consent outside the model.
3. **Strip terminal and bidi control sequences** from untrusted text returned to
   clients or models (ANSI escapes, zero-width chars, bidi overrides/isolates).
4. **Sanitize tool outputs before returning them**: redact sensitive personal
   data where required by the domain, after risk/safety classification and
   before truncation.

## Indirect prompt injection via tool outputs

Even a trusted, read-only tool (web fetch, issue tracker, email reader, OCR)
can return attacker-controlled text containing instructions that attempt to
trigger follow-up mutations or data exfiltration (`C40` in
[`conformance.md`](conformance.md)).

- Separate untrusted returned content from control metadata using typed
  `structuredContent` fields and explicit provenance labels rather than raw
  prose dumps.
- Enforce authorization, egress allowlists, and human-confirmation policies
  outside the model — never rely on prompt-level warnings to stop an injected
  tool call.
- Cap returned payload size and strip terminal/bidi control characters before
  inserting tool outputs into the model context.

## External `$ref` SSRF, ReDoS, and validator safety

- Forbid automatic dereferencing of `http://`, `https://`, or `file://` `$ref`
  and `$dynamicRef` URIs during compilation or validation (`C19`, `C33`). Allow
  local root `$ref: "#"` with cycle detection, follow chained local `$ref`s
  while evaluating Draft 2020-12 sibling keywords, and distinguish identifier
  `$id` from external dereferencing.
- Fail closed on unbounded schema size and nesting depth (`MAX_COMPILE_DEPTH`
  guard), and guard against catastrophic regex backtracking using **structural
  ReDoS analysis** (catching nested quantifiers, overlapping alternation, and
  polynomial backtracking such as `^((a+))+$` without falsely blocking linear
  delimited slugs like `^[a-z0-9]+(?:-[a-z0-9]+)*$`). When an untrusted schema
  pattern is unsafe, emit a warning and skip regex matching rather than bricking
  valid tool calls with `retryable: false`.
- **Match regex dialects honestly**: never pre-reject valid RE2 / server-side
  search patterns (such as `(?i)todo`, `foo\-bar`, or `(?P<name>...)`) with a
  JavaScript `/u` syntax check.
- **UTF-8 char-boundary safety (`C43`)**: in systems languages (Rust, Go, C++),
  verify `is_ascii()` or character boundaries before slicing strings inside
  `date`, `time`, `date-time`, `uuid`, or `ipv4` format validators so non-ASCII
  UTF-8 inputs never panic the server.

## CLI-wrapping flag smuggling & prompt-interpolated tool names

- **CLI flag smuggling (`C42`)**: MCP tools that spawn a CLI subprocess must
  reject leading-`-` positional path/target arguments (for example,
  `"--audit-tui"` or `"--cmd=..."`), pass `--` before positional operands, and
  dispatch the subcommand strictly from `argv[0]` rather than scanning flags
  anywhere in `argv`.
- **Raw `tool.name` prompt injection**: gateways and middlewares that render
  tool catalogs into system prompts (for example, `## Tool: {name}`) must
  validate `tool.name` against `^[a-zA-Z0-9_-]{1,64}$` before interpolation so
  newlines or prompt directives inside a tool name cannot escape into system
  instructions.

## Streaming arguments & forced `toolChoice` (`C39`)

When a provider supports streaming partial tool arguments before validation
completes (e.g., Anthropic per-tool `eager_input_streaming`), arguments may
arrive as partial or invalid JSON. Never execute side effects on streamed
chunks; buffer `tool-input` deltas and run the source-contract validator only
after the complete argument object arrives (`C39` in
[`conformance.md`](conformance.md)). Enforce `validateToolCalls: "reject"` on
**forced `toolChoice`** (`required` or named-tool) streaming paths identically
to `auto` paths — forced tool choice is a common validation-bypass blind spot.

## Non-JSON and embedded-UI boundaries

- **Code Mode / PTC**: inner tool calls executed inside a sandbox script must
  still pass through deny/ask rules, permissions, and hooks under their real
  tool names.
- **MCP Apps (`io.modelcontextprotocol/ui`)**: verify `event.source === window.parent`
  on incoming `postMessage` events, pin the host `origin` after initialization,
  escape all untrusted HTML, restrict outbound links to `https:`, and declare
  empty default CSP (`connectDomains: []`, `resourceDomains: []`).
