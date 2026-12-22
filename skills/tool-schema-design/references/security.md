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

## External `$ref` SSRF and schema-validation DoS

- Forbid automatic dereferencing of `http://`, `https://`, or `file://` `$ref`
  and `$id` URIs during compilation or validation (`C19`, `C33`).
- Fail closed and enforce bounded schema size, nesting depth, and regex
  evaluation time (guarding against catastrophic backtracking in `pattern` and
  deeply nested `anyOf`/`oneOf` composition).

## Streaming arguments (`eager_input_streaming`)

When a provider supports streaming partial tool arguments before validation
completes (e.g., Anthropic per-tool `eager_input_streaming`), arguments may
arrive as partial or invalid JSON. Never execute side effects on streamed
chunks; run the source-contract validator only after the complete argument
object arrives (`C39` in [`conformance.md`](conformance.md)).

## Non-JSON and embedded-UI boundaries

- **Code Mode / PTC**: inner tool calls executed inside a sandbox script must
  still pass through deny/ask rules, permissions, and hooks under their real
  tool names.
- **MCP Apps (`io.modelcontextprotocol/ui`)**: verify `event.source === window.parent`
  on incoming `postMessage` events, pin the host `origin` after initialization,
  escape all untrusted HTML, restrict outbound links to `https:`, and declare
  empty default CSP (`connectDomains: []`, `resourceDomains: []`).
