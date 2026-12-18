# Deep Dive: Failure Modes and Production Reasoning

This file separates documented provider behavior, research claims, and house
practice. Do not turn a paper result or a single provider example into a
universal schema rule.

Labels:

- **[documented]**: supported by current primary provider or protocol docs.
- **[paper]**: a research result that may be model, dataset, or implementation
  specific.
- **[practice]**: an engineering policy derived from failure containment.

## 1. The deepest bug is semantic collapse [practice]

A provider rejection is visible. A schema accepted with changed meaning is more
dangerous.

Examples:

- An optional nullable field becomes required nullable, collapsing missing and
  explicit null.
- A closed source object becomes open because an adapter drops
  `additionalProperties: false`.
- A numeric range disappears from the wire grammar and no source validator runs.
- A JSON Schema null union is rewritten to an OpenAPI `nullable` keyword on a
  JSON Schema surface that may ignore it.
- A provider-level rule is copied to a different API surface owned by the same
  company.

The compiler must report these as semantic or enforcement changes, not as
successful normalization.

## 2. Schema support has multiple levels [practice]

Record capabilities separately:

1. **Transport accepts** the request field.
2. **Server validates** the schema vocabulary.
3. **Decoder constrains** generation to the schema.
4. **Tool choice is guaranteed** when requested.
5. **Arguments satisfy the wire schema**.
6. **Arguments satisfy the application source contract**.
7. **Execution is authorized and safe**.

An enum in a non-strict prompt is a hint. A constrained decoder may guarantee the
wire enum but cannot guarantee authorization, business invariants, freshness, or
safe side effects.

## 3. Strict mode has real costs [documented]

Strict generation usually compiles a schema into a grammar. Providers document
first-use latency, grammar caching, and complexity limits. The exact constraints
vary by surface:

- OpenAI strict requires closed objects and all properties required (and
  Responses may silently fall back to `strict: false` when `strict` is omitted).
- **Anthropic**: `strict` tools, optional fields, and union fields are capped **combined across strict tools and `output_config.format`** (see [`provider-matrix.md`](provider-matrix.md)), then subject to internal grammar-size limits. Note `strict: true` cannot be paired with Programmatic Tool Calling, and newest models plus manual extended thinking reject forced `tool_choice: any/tool`.
- **Bedrock**: validates a Draft 2020-12 subset, requires explicit `additionalProperties: false`, and enforces its own optional/union limits and cold-compile timeout (see [`provider-matrix.md`](provider-matrix.md)).
- **DeepSeek strict beta**: validates its documented subset and rejects unsupported schema types.
- **Real-world MCP hosts**: hosts such as `openai/codex` (`codex-rs`) silently strip descriptions, drop `$defs`/`$ref`, and collapse deeply nested nodes when normalized `inputSchema` exceeds their compaction threshold (see [`provider-matrix.md`](provider-matrix.md)).

Consequences:

- Keep active schemas and tool catalogs focused.
- Keep wire schemas byte-stable when provider caches key on schema identity.
- Treat a new schema or adapter output as a deployment-affecting change.
- Put cross-field business logic in the source validator and handler rather than
  forcing every rule into the grammar.

## 4. SDKs can be schema compilers [documented]

An SDK helper is not neutral serialization. For example, Anthropic splits its
SDK helpers: tool helpers (`betaZodTool`, `@beta_tool`) send `input_schema` raw
and only validate arguments at execution time, whereas structured-output helpers
(`zodOutputFormat`, `messages.parse`) remove unsupported constraints, move them
into descriptions, close objects, and filter formats.

Therefore the target profile includes:

- SDK name and version
- source-schema generator version, such as Pydantic or Zod
- generated wire schema
- post-generation parser or validator

Upgrading an SDK can change behavior even when application source code and model
remain unchanged.

## 5. Tool-count pressure [documented + practice]

Providers publish different hard limits, and model quality can degrade before a
hard limit is reached. Do not turn a house budget such as 20 active tools into a
universal protocol cap.

Mitigations:

- select tools per turn or sub-agent
- use provider tool search or dynamic loading when available
- namespace only where it improves disambiguation
- consolidate one natural workflow rather than every backend endpoint
- evaluate wrong-tool rate as the active catalog grows

## 6. Description engineering [documented + practice]

Primary provider guidance consistently treats clear descriptions as important.
The highest-leverage information is usually the boundary against adjacent tools:
when not to use this tool and which tool to use instead.

Description changes can fix observed selection and argument mistakes, but they
must not replace structural validation. A sentence saying "positive integer"
does not enforce an integer or positivity.

## 7. Failure taxonomy [practice]

Classify a failure before changing the schema:

1. **Selection failure**: wrong tool or no tool.
   - Improve name, use and non-use boundaries, catalog selection, or examples.
2. **Wire-schema failure**: target rejects or miscompiles the schema.
   - Fix the target profile or adapter; do not weaken the source globally.
3. **Argument-shape failure**: missing field, wrong type, invented field.
   - Use strict decoding where appropriate, improve descriptions, and validate.
4. **Semantic argument failure**: wire-valid but application-invalid value.
   - Preserve source constraints, return actionable errors, and retry safely.
5. **Recovery failure**: model repeats the same invalid call.
   - Improve error codes and retry hints; cap retries and surface to the user.
6. **Execution-safety failure**: valid call lacks authorization or has unsafe
   side effects.
   - Enforce policy outside the model, use idempotency, and require confirmation
     where appropriate.
7. **Adapter drift**: provider, model, SDK, or aggregator changes behavior.
   - Pin versions, store generated wire schemas, and rerun conformance tests.

## 8. Research claims need scoped citations [paper]

Benchmarks such as JSONSchemaBench, BFCL v4 (including 2026 audits),
IFEval-FC, MCP-Atlas, MCPEvol-Bench, ToolRobustBench, ToolMaze, MCP-Injector,
and MCPTox can reveal useful failure modes. Their numbers are not portable
unless the artifact records:

- paper version and table or figure
- model and decoding backend
- schema set and task distribution
- strict versus prompt-only mode
- whether the result measures acceptance, compilation, argument validity, or
  end-task success

Do not copy headline percentages into the house rules without that scope. Prefer
qualitative takeaways in the skill and keep exact results in a dated research
note.

## 9. Security and tool calls as RPCs [practice]

Security controls (RPC validation, TOFU definition hashing, annotation lies,
external `$ref` SSRF/DoS, streaming arguments, and MCP Apps isolation) are
maintained in [`security.md`](security.md).

## 10. Evaluation should measure consistency [practice]

A production evaluation suite includes:

- correct tool selection
- false-positive tool selection
- argument type and required-field validity
- source-contract validity after decoding
- missing versus null preservation
- multi-tool sequencing
- error recovery and retry count
- idempotency behavior
- latency and grammar-compilation cold start
- token cost and active catalog size
- **price-weighted cost per completed task** (not per request): weight output,
  uncached input, and cached input tokens separately. Because every turn resends
  the prefix, shrinking tool descriptions while adding extra turns can be a net
  cost increase.
- **with-vs-without MCP counterfactuals**: run the same held-out tasks with and
  without the tool or extension, comparing both outcome quality and cost. Re-run
  when models change; a tool that helped earlier may now add cost without value.
- **trajectory review of passing runs**: agent feedback tools suffer from
  self-report bias — agents only report issues they notice. Inspect full
  trajectories of *passing* runs to catch silent thrash (guessing URLs after
  404s, probing missing enum lists through errors, redundant polling).
- **2x2 diagnostic** (score outcomes, not call count): if results improve when
  the tool is called but it is rarely called, fix **discoverability**; if it is
  called frequently with no improvement, fix or remove the **tool**.
- variance across repeated runs

A high average pass rate can hide a costly tail. Track consistency and failure
classes, not only pass-at-one.

## Primary references

Provider and protocol links are maintained in
[`provider-matrix.md`](provider-matrix.md). Conformance cases and the expected
compiler diagnostics are in [`conformance.md`](conformance.md).
