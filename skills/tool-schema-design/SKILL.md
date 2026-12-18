---
name: tool-schema-design
description: >-
  Designs portable JSON Schemas for LLM tool and function calling without
  silently changing meaning. Use when authoring OpenAI function parameters,
  Anthropic tool input_schema, Gemini or Vertex FunctionDeclaration schemas,
  Bedrock strict tools, MCP inputSchema, or Zod and Pydantic-generated schemas;
  when required, nullable, additionalProperties, anyOf, oneOf, refs, formats,
  defaults, or constraints behave differently across targets; or when building
  a schema adapter. Separates the semantic source contract, target profile,
  wire schema, and runtime validator; grades transforms as exact, reversible,
  lossy, or unsupported; and provides provider-surface rules, authoring guidance,
  diagnostics, and conformance cases.
license: MIT
metadata:
  author: minpeter
---

# Tool Schema Design

Design tool schemas as a compilation problem, not as a search for one JSON
object that every provider accepts.

## Rule zero: there is no universal wire schema

Providers expose different schema dialects, strict-mode rules, model limits,
and SDK transforms. A schema that is valid for one target can be rejected by
another, or worse, accepted with different meaning.

Use four layers:

1. **Semantic source contract**: the application's full meaning.
2. **Target profile**: provider, API surface, version, model, strict flag, SDK,
   and verification date.
3. **Wire schema compiler**: transforms the source for exactly that target and
   reports every semantic or enforcement change.
4. **Runtime validator**: validates returned arguments against the source
   contract before execution.

```text
semantic source contract
        ↓ compile(target profile)
wire schema + diagnostics + decoder
        ↓ provider/model
returned arguments
        ↓ decode + validate(source contract)
trusted application input
```

Never call a lowest-common-denominator wire schema the canonical schema. It has
already discarded meaning.

## Non-negotiable invariants

1. **Preserve the source contract.** Keep real requiredness, nullability,
   defaults, enums, formats, constraints, refs, recursion, and open or closed
   object intent in the source. A target adapter may lower a feature, but may
   not erase it silently.
2. **Tool arguments form an object.** The root is an object for portable tool
   input. A genuine no-argument tool uses an empty object. Never invent a dummy
   required field to satisfy a provider.
3. **Requiredness and nullability are independent.** Missing and explicit
   `null` are different states unless the application deliberately merges them.
4. **Arrays have one schema-valued `items`.** Do not encode arrays as strings or
   omit the item type.
5. **Pin the target surface.** `Gemini parameters` and
   `Gemini parametersJsonSchema` are different targets. So are raw provider
   APIs, cloud wrappers, and SDK-generated schemas.
6. **Validate twice.** Validate the compiled wire schema before sending it, then
   validate model arguments against the semantic source before execution.
7. **No silent loss.** Every dropped keyword, widened value set, merged state,
   or changed object policy produces a diagnostic.

## Requiredness and nullability

Model these four contracts explicitly:

| Source contract | Valid states |
|---|---|
| required `T` | value |
| required `T | null` | value, explicit null |
| optional `T` | missing, value |
| optional `T | null` | missing, explicit null, value |

An all-properties-required target can encode optional non-nullable `T` as
required `T | null`, then decode `null` back to missing. That transform is
reversible because the source never permits explicit null. When `T` carries an
`enum`, `const`, `$ref`, or other constraints, the nullable transform must wrap
or extend the complete constrained schema. Merely adding `null` to `type` while
an `enum` still excludes null is not a valid sentinel encoding.

The same target cannot faithfully encode optional nullable `T | null`. Both
missing and explicit null become `null`. This is an unrecoverable distinction
loss and must be rejected by default.

## Compiler contract

A compiler returns more than a JSON object:

```ts
type Fidelity = "exact" | "reversible" | "lossy" | "unsupported";
type Enforcement = "grammar" | "runtime" | "descriptive" | "none";

type Diagnostic = {
  path: string;
  code: string;
  fidelity: Fidelity;
  enforcement: Enforcement;
  distinction_lost: boolean;
  message: string;
  action: string;
};

type CompileResult = {
  targetId: string;
  wireSchema?: unknown;
  decoder?: "identity" | "null-sentinel-to-missing";
  diagnostics: Diagnostic[];
};
```

Default policy:

- `exact`: allow.
- `reversible`: allow only with the declared decoder and round-trip tests.
- `lossy`: block when a semantic distinction is lost. A widened wire grammar
  may be allowed only with an original-schema runtime validator, safe retry
  behavior, and an explicit policy decision.
- `unsupported`: do not send the request.

Two losses that look similar are operationally different:

- Removing `minimum: 1` from the wire schema widens generation, but the source
  validator can still detect an invalid value and request a retry.
- Collapsing missing and explicit null cannot be recovered after generation.
  Runtime validation cannot tell which state the model intended.

## Target profile

A target ID must identify the actual contract, not merely the company:

```json
{
  "id": "gemini.generateContent.function.parametersJsonSchema",
  "provider": "google",
  "api_surface": "generateContent.FunctionDeclaration.parametersJsonSchema",
  "api_version": "v1",
  "model": "<exact model snapshot>",
  "strict": false,
  "sdk": "<name or raw-http>",
  "sdk_version": "<pinned version>",
  "verified_at": "2026-12-18"
}
```

Compatibility claims without the surface, mode, and version are discovery
notes, not production evidence. See
[`references/provider-matrix.md`](references/provider-matrix.md).

## Portable authoring profile

Use this profile to reduce adapter work for new tools. It is not a universal
wire format and it does not justify deleting meaning from an existing source.

- Object root; empty object allowed for no-argument tools.
- Concrete JSON types and schema-valued array `items`.
- Honest `required` lists and explicit nullability.
- String enums for genuinely closed sets.
- Descriptions for the tool and every non-obvious field.
- Simple nesting and small active tool catalogs.
- Prefer `anyOf` over `oneOf` only when the selected targets document it.
- Treat refs, defaults, formats, patterns, and numeric or length constraints as
  source semantics to be lowered per target, not as globally forbidden syntax.
- Avoid root unions, conditionals, and complex composition unless every target
  profile has a conformance result for that shape.

## Adapter decisions by target

The full evidence table is in
[`references/provider-matrix.md`](references/provider-matrix.md). These are the
house decisions:

- **OpenAI strict function tools**: close every object, require every property,
  and use a nullable wire union only for an optional non-nullable source field
  (include `null` in `enum` arrays too; note `["string", "null"]` still allows
  `""`). Decode null back to missing. Reject optional nullable fields unless the
  application explicitly accepts state collapse. Set explicit `strict: true` and
  verify the returned tool did not silently fall back to `strict: false` on
  Responses. For GPT-6+ models, use the Responses API for tool calling and parse
  structured output only from final-answer `phase` messages.
- **Anthropic strict, raw API**: set `strict: true`, preserve honest optional
  fields and unions within Anthropic's request-wide limits (20 strict tools, 24
  optional parameters, 16 union-typed parameters combined across strict tools
  and `output_config.format`, 180s compile timeout), and emit
  `additionalProperties: false` for source-closed objects. Do not silently
  close an intentional open map; reject it or mark it lossy. Note that
  `strict: true` cannot be combined with code-execution callers in
  `allowed_callers`, and newest Claude models (Opus/Sonnet 5.5, Fable/Mythos
  5.1/5.2) return 400 on forced `tool_choice: any/tool`.
- **Anthropic SDK surfaces (split tool vs. structured output)**: current TS
  (`betaZodTool`) and Python (`@beta_tool`) tool helpers send `input_schema`
  **raw** without running `transformJSONSchema` / `transform_schema`; they only
  validate arguments at execution time. Auto-transforming helpers apply to
  structured outputs (`zodOutputFormat`, `messages.parse`), and
  `jsonSchemaOutputFormat` does not runtime-validate stripped constraints. Pin
  the SDK version and run `transform_schema` explicitly if you need lowered
  strict tool schemas.
- **Gemini or Vertex typed `parameters`**: compile to the typed OpenAPI-style
  `Schema` dialect. Use `nullable: true` there, not in JSON Schema. Gemini API
  typed `Schema` omits `additionalProperties`/`defs`/`ref`, whereas Vertex typed
  `Schema` documents `additionalProperties`, `ref`, and `defs` (without `$`;
  max recursion depth 2). If the typed surface cannot express a source feature,
  emit a runtime-enforced diagnostic.
- **Gemini or Vertex `parametersJsonSchema` and Interactions API**:
  `parametersJsonSchema` is GA in `v1` on both Gemini API and Vertex (mutually
  exclusive with `parameters`); keep source JSON Schema syntax and never rewrite
  null unions to `nullable`. For new Gemini projects, prefer the **Interactions
  API** (GA June 2026), which accepts JSON Schema directly in `parameters` and
  `response_format.schema`. In Python `google-genai` 2.18.0+, callables emit
  `parameters_json_schema` by default. For large catalogs, **Gemini API Tool
  Retrieval** (2026-11-19) loads parameter schemas on demand while preserving
  the prefix cache.
- **DeepSeek strict beta**: use the beta base URL and set every function strict.
  Close every object, require every property, filter formats to the documented
  allowlist, and remove unsupported length and array-size constraints only with
  diagnostics. The current docs do not establish a portable null encoding, so
  do not guess how to represent optional fields. Note that `128` is the function
  **name length** limit, not a tool-count cap.
- **Cohere Chat API V2 `strict_tools`**: **every** object (including nested
  objects) needs at least one required property, `not`/`oneOf`/`allOf` are
  rejected, and the request has a 200-field aggregate limit. A no-argument or
  all-optional object is unsupported in strict mode; disable strict for that
  request or withhold the tool. Never add a sentinel parameter.
- **Bedrock strict tools**: select the exact API surface and model. Emit
  `additionalProperties: false` explicitly (omitting it fails with 400
  ValidationException), reject or mark open-map sources as lossy, respect
  request limits (12 optional, 16 union-typed, ~90s compile, 24h cache), use
  `$defs` (no recursion), `pattern` (no lookaround/backrefs), and `minItems`
  0/1 only.
- **xAI (Grok) tool inputs** (`api.grok.com/v1` / `docs.grok.com`): strict input
  generation is implicit. Preserve optionality through omission from `required`,
  preserve nullability with JSON Schema null, recursive `$defs` is supported
  (not recursive `definitions` in `text.format`), up to 1,000 tools and 14
  enforced formats.
- **Fireworks tool parameters**: use its current JSON Schema profile, including
  documented refs, recursion, and `unevaluatedProperties: false` semantics on
  objects with `properties`; pin the deployment or model because support
  changed in mid-2026. Treat best-effort `pattern` enforcement as such.
- **OpenAI-compatible providers, aggregators, and serving engines**: never infer
  OpenAI strict behavior from the request envelope. Kimi defaults `strict` to
  `true` (and can return 200 without warning on unsupported schemas); Qwen can
  return unconstrained 200 on unsupported models/multimodal inputs; vLLM and
  SGLang depend on pinned engine commit, parser, and grammar backend
  (`XGrammar`, `llguidance`, or `outlines`). See `references/provider-matrix.md`.
- **MCP (`2026-07-28` and `2025-11-25`)**: emit a valid JSON Schema object
  (default Draft 2020-12; `outputSchema` may have any root in `2026-07-28`,
  though `2025`-era SDKs wrap non-object roots in `{ "result": ... }`). For a
  no-argument tool use `{ "type": "object", "properties": {}, "required": [], "additionalProperties": false }`.
  Keep `inputSchema` compact (some hosts like OpenAI Codex silently strip
  descriptions/refs above 5,000 bytes), enforce catalog-wide `tools/list` +
  `instructions` byte/token budgets (`C35`), emit canonical byte-identical
  serialization without mid-session schema mutation (so prompt caches stay
  intact), emit `ttlMs`/`cacheScope`, and validate arguments on the server
  regardless of host behavior.

Unprofiled providers are not "OpenAI strict" merely because their transport is
OpenAI-compatible. Add a target profile only after official-doc review and a
wire conformance test.

## Tool design beyond the schema

- **Names**: self-describing `verb_noun` or service-prefixed names. Keep names
  stable after deployment.
- **Descriptions**: state what the tool does, when to use it, when not to use it
  and the alternative, what it returns, and material caveats. Write for routing
  (~100-token target), move multi-step playbooks into lazily loaded skills, and
  periodically **unhobble** obsolete boosters as models improve.
- **Catalog size & surface choice**: expose the smallest relevant active set.
  Load a few dozen tools directly (split around ~10 overlapping tools); use
  native `defer_loading` / `tool_search`, `allowed_tools` (to preserve prompt
  cache), **Skills over MCP**, or Code Mode / programmatic tool calling for
  large typed catalogs rather than sending the long tail on every turn. Compare
  MCP vs CLI on the **stateful REPL vs stateless** axis and team governance
  needs (see `references/authoring.md`).
- **Outputs**: return compact high-signal data and stable semantic IDs. When
  using MCP, pair `outputSchema` and `structuredContent` where useful (enabling
  typed Code Mode stubs), watch `outputSchema` token bloat, avoid copying audit
  logs into model-visible text (**no audit echo**), redact PII after risk
  scoring, and use short-lived signed URLs for large out-of-band files.
- **Errors & interaction**: separate protocol errors (`-32602`), mid-call input
  requests (`resultType: "input_required"`), and model-visible execution errors
  (`isError: true`). Execution errors say what must change (enumerating allowed
  values/recovery commands) and whether retry is safe. Handle headless/CI cancel
  and timeout for MCP elicitation (`C36`), and consider a standalone feedback
  tool paired with optional `intent`/`rationale`.
- **Mutations**: make retries idempotent or provide idempotency keys.
- **Security**: treat the **entire** remote tool definition (name, description,
  parameter names/descriptions, `enum`, `title`, `outputSchema`, `annotations`,
  `instructions`) as untrusted input. Sanitization/filtering alone cannot
  establish safety: pin the complete definition hash (TOFU against rug pulls),
  never trust remote `readOnlyHint`/`destructiveHint` for auto-approval, forbid
  external `$ref` fetches, bound schema evaluation against DoS, and enforce
  authorization/consent outside the model.
- **Evals**: test tool selection, argument validity, multi-call recovery,
  latency, **price-weighted cost per completed task**, with-vs-without MCP
  counterfactuals, passing-run trajectories (for silent thrash), retries, and
  execution safety on held-out tasks.

Writing templates are in
[`references/authoring.md`](references/authoring.md). Failure modes and research
notes are in [`references/deep-dive.md`](references/deep-dive.md).

## Required workflow

1. Define or generate the semantic source contract.
2. Record missing versus null semantics explicitly.
3. Select a versioned target profile.
4. Compile and inspect diagnostics.
5. Reject unsupported or unapproved distinction-losing transforms.
6. Validate the wire schema against the target profile.
7. Run the conformance cases in
   [`references/conformance.md`](references/conformance.md).
8. Send the request.
9. Decode reversible transport encodings.
10. Validate arguments against the source contract.
11. Authorize and execute the tool.
12. Re-run tool evals after any name, description, schema, adapter, model, API,
    or SDK change.
