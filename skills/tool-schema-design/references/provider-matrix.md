# Provider Matrix: Versioned Tool-Input Targets

This matrix records tool-input behavior by API surface, not by provider brand.
It was re-verified against primary documentation and pinned open-source
implementations on **2026-12-18**.

A row is still incomplete until a project pins its exact model, SDK/gateway
version, and (for self-hosted engines) parser/grammar backend, then runs the
conformance cases. Documentation acceptance is not the same as schema
validation, constrained decoding, guaranteed tool choice, or guaranteed
application-valid arguments.

## Evidence levels

Use these labels in adapter code and reviews:

| Label | Meaning |
|---|---|
| `documented` | The official provider documentation states the behavior. |
| `source-code` | Behavior is established by inspecting the official open-source implementation at a pinned commit when prose docs are silent or less specific. |
| `example-only` | An official example uses the shape, but no normative support statement was found. |
| `sdk-transform` | An official SDK rewrites the source schema before sending it. |
| `live-tested` | The exact model, surface, and SDK combination passed a recorded request test. |
| `unknown` | Do not infer support from wire compatibility or a neighboring surface. |

## Evidence ledger

The labels below attach an evidence level and primary source to each target ID
used by both matrix tables. A cell that says `unknown` still overrides the
row-level label; the ledger does not turn an example into a support guarantee.

| Target ID | Evidence | Primary source |
|---|---|---|
| `openai.responses.function.strict`, `openai.chat.function.strict` | `documented` | [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) |
| `openai.agents.tool.function` | `documented` | [OpenAI Agents API functions](https://developers.openai.com/api/docs/guides/agents-api/tools/functions) |
| `anthropic.messages.tool.strict.raw` | `documented` | [Anthropic strict tool use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/strict-tool-use), [Structured outputs limits](https://platform.claude.com/docs/en/build-with-claude/structured-outputs#schema-complexity-limits) |
| `anthropic.tool.sdk.passthrough` | `source-code` | `anthropic-sdk-typescript` `sdk-v1.22.0` (`@anthropic-ai/sdk@1.22.0`), `anthropic-sdk-python` `v2.22.0` (`betaZodTool` / `@beta_tool`) |
| `anthropic.structured_output.sdk.transform` | `sdk-transform` | `transform-json-schema.ts` / `_parse/_transform.py` (`zodOutputFormat`, `messages.parse`) |
| `gemini.generateContent.function.parameters` | `documented` | [Gemini GenerateContent API](https://ai.google.dev/api/generate-content) |
| `gemini.generateContent.function.parametersJsonSchema` | `documented` | [Gemini GenerateContent API (`v1`)](https://ai.google.dev/api/generate-content) |
| `gemini.interactions.function.parameters` | `documented` | [Gemini Interactions API](https://aistudio.google.com/docs/interactions-overview) |
| `vertex.v1.function.parameters` | `documented` | [Vertex Schema reference](https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/rest/v1/Schema) |
| `vertex.v1.function.parametersJsonSchema` | `documented` | [Vertex function calling](https://docs.cloud.google.com/gemini/platform/models/tools/function-calling) |
| `deepseek.beta.chat.function.strict` | `documented` | [DeepSeek tool calls](https://api-docs.deepseek.com/guides/tool_calls/) |
| `cohere.v2.chat.strict_tools` | `documented` | [Cohere tool parameter types](https://docs.cohere.com/docs/tool-use-parameter-types), [Cohere structured outputs](https://docs.cohere.com/docs/structured-outputs-json) |
| `bedrock.converse.tool.strict`, `bedrock.invokeModel.claude.tool.strict` | `documented` | [Amazon Bedrock structured outputs](https://docs.aws.amazon.com/bedrock/latest/userguide/structured-output.html) |
| `xai.tool.input` | `documented` | [Grok / xAI docs](https://docs.grok.com) (`api.grok.com/v1`) |
| `fireworks.chat.function.parameters` | `documented` | [Fireworks tool calling](https://docs.fireworks.ai/guides/function-calling), [JSON Schema support](https://docs.fireworks.ai/structured-responses/structured-response-formatting) |
| `mistral.chat.function.strict` | `documented` | [Mistral chat API](https://docs.mistral.ai/api/endpoint/chat), [Custom structured outputs](https://docs.mistral.ai/inference/conversations/structured-output/custom) |
| `qwen.dashscope.chat.function` | `documented` | [Qwen OpenAI-compatible API](https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions), [Structured output](https://www.alibabacloud.com/help/en/model-studio/qwen-structured-output) |
| `glm.zai.chat.function` | `documented` | [Z.AI chat completion](https://docs.z.ai/api-reference/llm/chat-completion), [Function calling](https://docs.z.ai/guides/capabilities/function-calling) |
| `kimi.moonshot.chat.function` | `documented` | [Kimi chat API](https://platform.kimi.ai/docs/api/chat), [response_format guide](https://platform.kimi.ai/docs/guide/response_format) |
| `openrouter.chat.function` | `documented` | [OpenRouter API](https://openrouter.ai/docs), [Auto Exacto](https://openrouter.ai/docs/guides/routing/auto-exacto) (re-verified 2026-12-23; live Markdown at `.md`) |
| `litellm.proxy.function` | `source-code` | `BerriAI/litellm` (`cbe95ee2`, 2026-12-18) |
| `vercel.ai-sdk.tool` | `source-code` | `vercel/ai` (`ai@7.1.14`, `@ai-sdk/openai@4.0.140`, 2026-12-18) |
| `vllm.openai.chat.function` | `source-code` | `vllm-project/vllm` (`956def40`, 2026-12-18) |
| `sglang.openai.chat.function` | `source-code` | `sgl-project/sglang` (`70dae2b0`, 2026-12-18) |
| `grammar-backend.xgrammar`, `grammar-backend.llguidance` | `source-code` | `mlc-ai/xgrammar`, `guidance-ai/llguidance` (verified 2026-12-18) |
| `mcp.2026-07-28.inputSchema` | `documented` | [MCP tools specification 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) |
| `mcp.2025-11-25.inputSchema` | `documented` | [MCP tools specification 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) |

## Target identity and core object rules

| Target ID | Surface and mode | Requiredness | Closed objects | Null and optional semantics | No-argument tool |
|---|---|---|---|---|---|
| `openai.responses.function.strict` | Responses API function tool; set explicit `strict: true` (omitting may silently fall back to `false`) | Every property must be in `required` | `additionalProperties: false` on every object | Optional non-nullable uses null sentinel (include `null` in `enum` too; `["string","null"]` still allows `""`); optional nullable collapses missing vs null | Closed empty object (`{"type":"object","properties":{},"required":[],"additionalProperties":false}`); supported via Standard Schema in `openai-node` `v7.78.0`+ (GitHub release; npm `latest` `7.77.0` on 2026-12-18) |
| `openai.chat.function.strict` | Chat Completions; non-strict default unless `strict: true`. GPT-5.4+ disallows tool calling when `reasoning_effort != "none"`; GPT-6 Astra / 6.1 Sol / 6.1 Terra / 6.2 Astra / 6.3 Astra require Responses for tool calling | Same strict requirements | Same strict requirements | Same strict encoding issue | Closed empty object; no dummy field |
| `openai.agents.tool.function` | Agents API (public beta 2026-09-10); `agent.tools` replaces full list on update | Same strict rules when enabled | Same strict rules when enabled | Same; **output keys may arrive alphabetically ordered** | Closed empty object |
| `anthropic.messages.tool.strict.raw` | Messages API `strict: true` (GA, no beta header; API `2026-10-21`) | Honest optional properties within combined limits | `additionalProperties: false` required | JSON Schema unions and optional properties are distinct | Empty object; test on target model |
| `anthropic.tool.sdk.passthrough` | TS `betaZodTool` / Python `@beta_tool` | Sent raw (no auto-transform of `input_schema`) | Not injected automatically | Preserved as emitted; tool runner validates at execution time | Empty object |
| `anthropic.structured_output.sdk.transform` | `zodOutputFormat` / `messages.parse` / `transform_schema` | Preserved | SDK adds `additionalProperties: false` | Lowers `oneOf` to `anyOf`; `jsonSchemaOutputFormat` does **not** runtime-validate stripped constraints | N/A |
| `gemini.generateContent.function.parameters` | `FunctionDeclaration.parameters`, typed OpenAPI-style `Schema` | `required` is selective | No `additionalProperties`/`defs`/`ref` in Gemini `v1` discovery | Typed `nullable: true`; do not pass JSON Schema type arrays | Optional or empty typed object |
| `gemini.generateContent.function.parametersJsonSchema` | `FunctionDeclaration.parametersJsonSchema` (GA in `v1`; mutually exclusive with `parameters`) | JSON Schema `required` | Supports `additionalProperties: false` in examples | Keep JSON Schema syntax; never inject `nullable` | Empty JSON Schema object |
| `gemini.interactions.function.parameters` | Interactions API (GA June 2026; recommended for new Gemini projects) | JSON Schema `required` directly in `parameters` | JSON Schema directly | Standard JSON Schema null unions | Empty JSON Schema object |
| `vertex.v1.function.parameters` | Vertex `Schema` (now Gemini platform; REST path still `gemini-enterprise-agent-platform`) | `required` is selective | Has `additionalProperties`, `ref`, `defs` (without `$`), though function-schema supported list omits `additionalProperties` | Typed `nullable: true` | May omit or empty object |
| `vertex.v1.function.parametersJsonSchema` | Vertex `parameters_json_schema` (GA in `v1`) | JSON Schema `required` | JSON Schema directly | Never inject `nullable`; Python `google-genai` 2.18+ uses this by default for callables | Empty object or omitted |
| `deepseek.beta.chat.function.strict` | Chat Completions `/beta` base URL; all functions must set `strict: true` | Every property of every object must be required | `additionalProperties: false` on every object | `null` type not documented; do not guess optional-field encoding | Unknown; test before enabling strict |
| `cohere.v2.chat.strict_tools` | Chat API V2 with `strict_tools=True` (experimental) | **Every** object (including nested) needs >=1 required property | Supported subset; weak `additionalProperties` | Optional allowed only when >=1 other property is required per object | Unsupported in strict mode |
| `bedrock.converse.tool.strict` | Bedrock Converse / ConverseStream with `strict: true` | Selective (counts toward 12-optional per-schema limit) | `additionalProperties: false` **mandatory** (omission fails with 400) | `null` supported; `default` accepted as a generation hint (not enforced) and counts as optional | Test by model and surface |
| `bedrock.invokeModel.claude.tool.strict` | Bedrock InvokeModel Anthropic (Mantle endpoint explicitly documented for `output_config.format`; verify `tools[].strict` separately) | Same Bedrock subset | `additionalProperties: false` mandatory | Same Bedrock subset; do not substitute Anthropic-direct limits | Test by model and surface |
| `xai.tool.input` | `api.grok.com/v1`; strict input generation is implicit | Omission from `required` means optional | Defaults to `false` when `properties` is declared; free-form objects use `{"type":"object"}` | JSON Schema `null` supported | Empty object; live-test |
| `fireworks.chat.function.parameters` | Fireworks Chat Completions `parameters` | JSON Schema `required` is selective | Objects with `properties` get `unevaluatedProperties: false` automatically | `null` supported | Empty object; live-test |
| `mistral.chat.function.strict` | Mistral Chat API; `strict` defaults to `false` | Exact strict subset undocumented | Exact strict rules undocumented | Verify by live test | Test on target model |
| `qwen.dashscope.chat.function` | OpenAI-compatible; `strict` documented only on `response_format`, not per-tool | JSON Schema; undocumented on tools | Unknown | **Silent fallback**: unsupported models/multimodal fall back to `json_object` (200, unconstrained by schema) on `response_format` | Test on target model |
| `glm.zai.chat.function` | Z.AI Chat API; no per-tool `strict` or `response_format.json_schema` documented | Standard `tools` | Unknown | Only `json_object` and `tool_choice: "auto"` documented | Test on target model |
| `kimi.moonshot.chat.function` | Kimi Chat API; **`strict` defaults to `true`** | Follows MFJS subset | Follows MFJS subset | **Silent 200**: non-MFJS schemas (`anyOf`/`oneOf`/`$ref`) may return 200 with no warning | Test on target model |
| `openrouter.chat.function` | Aggregator; **Auto Exacto** runs by default on every tool-calling request, reordering providers by live throughput, tool-call error rate, and endpoint-pinned benchmarks | Downstream-dependent | Downstream-dependent | Auto Exacto validates tool calls with `@cfworker/json-schema` pinned to **Draft 7** + V8 `RegExp` (Draft 2019-09/2020-12 keywords like `unevaluatedProperties`/`$dynamicRef` are unenforced; non-JS regexes become `unvalidatable-schema`). Per-turn reordering can override sticky prompt-cache routing | Pin downstream provider or inspect Auto Exacto scores |
| `litellm.proxy.function` | Gateway / SDK translator | Downstream-dependent | Downstream-dependent | Can strip `strict` across translations; pin version and inspect output | Test per route |
| `vercel.ai-sdk.tool` | `ai@7.1.14` + provider packages | Per-provider normalizer; `zod4Schema` uses `io: "input"` | Provider-specific | Emits compatibility warnings; tool `strict` defaults to unset/omitted in source | Empty closed object |
| `vllm.openai.chat.function` | Self-hosted; depends on parser + grammar backend (`xgrammar`/`llguidance`/`outlines`) | Backend/parser-dependent | Backend-dependent | Structural tags skip parameter constraints when `function.strict` is `false` | Test with exact parser |
| `sglang.openai.chat.function` | Self-hosted; depends on parser + grammar backend + `SGLANG_TOOL_STRICT_LEVEL` | Backend/parser-dependent | Backend-dependent | Test `SGLANG_TOOL_STRICT_LEVEL` against exact commit | Test with exact parser |
| `mcp.2026-07-28.inputSchema` | MCP `2026-07-28` (stateless via SEP-2567/2575; JSON Schema 2020-12 via SEP-2106) | JSON Schema semantics | Explicitly controllable | JSON Schema semantics; `outputSchema` allows **any root** | `{"type":"object","properties":{},"additionalProperties":false}` |
| `mcp.2025-11-25.inputSchema` | Legacy MCP `2025-11-25`; default Draft 2020-12 | JSON Schema semantics | Explicitly controllable | JSON Schema semantics; `outputSchema` must be object root | `{"type":"object","properties":{},"additionalProperties":false}` |

## Composition, refs, constraints, and limits

| Target ID | Composition and refs | Formats and constraints | Notable request or schema limits |
|---|---|---|---|
| `openai.responses.function.strict` / `chat` | Nested `anyOf`, `$defs`, `$ref`, recursion. Root `anyOf`, `allOf`, `not`, conditionals rejected (`invalid_json_schema`). `oneOf` undocumented | 9 formats (`date-time`, `time`, `date`, `duration`, `email`, `hostname`, `ipv4`, `ipv6`, `uuid`); `minLength`/`maxLength` now explicitly documented; numeric & array bounds supported (dropped on existing fine-tuned models) | 5,000 object properties, depth 10, 120,000 name/def/enum/const chars, **1,000 total enum values**, **15,000 chars for a single enum >250 values**. Self-serve fine-tuning ended 2026-12-15; Assistants API ended 2026-08-26 |
| `anthropic.messages.tool.strict.raw` | `anyOf`, `$defs`/`$ref`; **no `oneOf`, no recursion** | 10 string formats; numeric/string-length/array bounds (beyond `minItems` 0/1) unsupported in raw strict; `pattern` limited; enum/const case-insensitive caveat | **20 strict tools, 24 optional params, 16 union params** (combined across strict tools + `output_config.format`), **180s compile timeout**, 24h cache. `strict` conflicts with PTC code-execution caller; newest models reject forced `tool_choice: any/tool` |
| `gemini.generateContent` / `gemini.interactions` / `vertex.v1` | `anyOf` (no root `anyOf`, sibling `anyOf` ignored on objects); `oneOf` acts like `anyOf`; `allOf` ignored. Vertex typed uses `ref`/`defs` without `$` (recursion depth **2**); Interactions/`parametersJsonSchema` use `$ref`/`$defs` | `minItems`/`maxItems` enforced; `minLength`/`maxLength`/`minProperties`/`maxProperties`/`uniqueItems`/`contains` stripped/ignored in Gemini normalization | Vertex: **512** declarations, max nesting depth **32**, recursion depth **2**. Gemini API: state-machine limit (`400 INVALID_ARGUMENT`) |
| `deepseek.beta.chat.function.strict` | `anyOf`, `$ref`/`$def` `[sic]` (vendor docs use singular `$def`), recursive refs | `pattern`, 5 formats (`email`, `hostname`, `ipv4`, `ipv6`, `uuid`), numeric bounds/`const`/`default`/`multipleOf`; **rejects** `minLength`/`maxLength`/`minItems`/`maxItems` | **No documented function-count cap** (`128` is max function **name length**). Parallel tool calling always on in Responses API |
| `cohere.v2.chat.strict_tools` | `anyOf`, `$ref`/`$def` `[sic]` (vendor docs use singular `$def`); **rejects `oneOf`, `allOf`, `not`** | `pattern` (no `^`/`$`/lookahead), 4 formats, `const`; numeric/length/array-length bounds unsupported | Max **200** fields across all tools in one request; >=1 required field **per object** |
| `bedrock.converse.tool.strict` | Draft 2020-12 subset: `anyOf`, limited `allOf`, internal `$ref`/`$defs`/`definitions`; **no recursion or external refs** | Formats (date/time/email/URI/IP/UUID); **`pattern` supported** (no lookaround/backrefs); `minItems` 0/1 only; numeric & `minLength`/`maxLength` unsupported | Max **12 optional** + **16 union-typed** properties **per schema** (across nested objects); compile ~**90s** (set timeout >=120s); **24h** cache |
| `xai.tool.input` | Root object or all-object `anyOf`/`oneOf`; `anyOf`/`oneOf`/`allOf` enforced (`oneOf` non-exclusive); **recursive `$defs` supported** (not recursive `definitions` in `text.format`); `not`/conditionals accepted-not-enforced | **14** enforced formats | Up to **1,000** tools |
| `fireworks.chat.function.parameters` | `anyOf`, `allOf`, `oneOf`, `$defs`/`definitions`/`$ref` (independent pools), recursion; no external `$ref` | Length/array bounds, `pattern` (best-effort; degrades silently to unconstrained string), defaults | Tool name max **64** chars; `response_format: json_schema` disables reasoning output |
| Grammar backends (`XGrammar` / `llguidance`) | XGrammar: overlapping `oneOf` falls back to `anyOf`; llguidance: no external refs | XGrammar: unsupported formats/`multipleOf` warn on stderr and drop; `pattern`+length not composed. llguidance: unknown format errors unless `x-guidance.lenient` | llguidance default `max_grammar_size=500_000`; property order fixed by default in both |
| `mcp.2026-07-28.inputSchema` | Full JSON Schema 2020-12 allowed on wire (SEP-2106); forbid auto-deref of network `$ref` | Protocol acceptance != model/host enforcement; server validates full contract | Names SHOULD be 1–128 chars `[A-Za-z0-9._-]`; deterministic `tools/list` order; `ttlMs`/`cacheScope` required (SEP-2549); `execution.taskSupport` moved to `io.modelcontextprotocol/tasks` (SEP-2663) |

## Required adapter transforms

### OpenAI strict
- Set explicit `strict: true` and verify the returned tool stays `strict: true` on Responses.
- Add `additionalProperties: false` recursively and put every property in `required`.
- Optional non-nullable field: encode complete constrained schema as nullable (`null` in `type` **and** in `enum`), decode wire `null` back to missing (`reversible`). Note `["string", "null"]` still allows `""`.
- Handle `400 invalid_json_schema` explicitly. Filter Responses output to `phase == "final_answer"` (or empty). Do not rely on key ordering on Agents API.
- For `tool_search` (`gpt-5.4+`), group deferred tools in namespaces (<10 functions) and use `tool_choice: { type: "allowed_tools" }` to preserve prompt caches.

### Anthropic strict
- Split `anthropic.tool.sdk.passthrough` from `anthropic.structured_output.sdk.transform`; do not assume `betaZodTool` or `@beta_tool` runs `transform_schema`.
- Count `strict` tools (<=20), optional fields (<=24), and union fields (<=16) **across strict tools + `output_config.format`**.
- Never combine `strict: true` with code-execution callers in `allowed_callers`, or `defer_loading: true` with `cache_control`.
- Never place PHI or secrets in schema names, `enum`, `const`, or `pattern` (cached up to 24h).

### Gemini and Vertex
- For new Gemini projects, target `gemini.interactions.function.parameters` (GA June 2026) to avoid the `parameters` vs `parametersJsonSchema` split.
- On `generateContent`, prefer raw JSON Schema in `parametersJsonSchema`; never send both fields together. In JS `@google/genai`, note the typed `parameters` converter skips `additionalProperties`.
- Keep recursive `$defs` refs optional/nullable and flatten nesting to avoid `400 INVALID_ARGUMENT` state-machine limits.
- For large catalogs, **Gemini API Tool Retrieval** (Preview, `v1beta`, Interactions API only, Gemini 3.6+/4, 2026-11-19) loads parameter schemas on demand while keeping the prefix cache intact; prefer it over mutating the full tool list mid-session.

### DeepSeek, Cohere, Bedrock, xAI, Fireworks
- **DeepSeek**: `/beta` base URL, all tools `strict: true`, drop unsupported length/item-count keywords with diagnostics, do not guess optional nullability.
- **Cohere**: verify >=1 required property on **every** object (including nested) and <=200 total fields; reject `not`/`oneOf`/`allOf`.
- **Bedrock**: always emit `additionalProperties: false`; keep optional <=12 and union <=16; use `$defs` (no recursion); set HTTP timeouts >=120s for cold compiles.
- **xAI**: use `api.grok.com/v1`; keep recursion in `$defs`, not `definitions`.
- **Fireworks**: inline external `$ref`; validate `pattern` app-side (best-effort degradation); note `json_schema` output disables reasoning.

### Aggregators and self-hosted engines
- For OpenRouter, LiteLLM, and Vercel AI SDK, pin **both** the gateway/SDK version and the downstream provider/model. Inspect post-translation wire schemas for silently dropped `strict` flags or stripped keywords.
- **OpenRouter Auto Exacto vs prompt caching** ([live doc](https://openrouter.ai/docs/guides/routing/auto-exacto), Markdown: `https://openrouter.ai/docs/guides/routing/auto-exacto.md`): Auto Exacto is enabled by default on requests with `tools` and reorders providers per turn using live throughput, request-level Tool Call Error Rate (Draft 7 via `@cfworker/json-schema` + V8 `RegExp`), and endpoint-pinned benchmarks (`TCF` ≥ 2,402 samples + `GPQA Diamond Unsaturated` ≥ 50 questions; derank below initial ~21-day median minus `2σ`). Because per-turn reordering can break sticky routing and wipe mid-session KV caches on large tool prefixes, opt out when cache hit rate dominates (`provider.sort: "price"`, `:floor` variant, or account default sort) — or keep Auto Exacto and shrink the cached prefix with OpenRouter Tool Search (`defer_loading: true`).
- For vLLM and SGLang, pin engine commit, tool parser, grammar backend (`xgrammar`/`llguidance`/`outlines`), and tokenizer/template. Verify `function.strict` behavior with structural tags.
- **Host normalizers**: `openai/codex` (`codex-rs`) runs progressive compaction (default configurable threshold **5,000 bytes**, max depth **3**): stripping descriptions, dropping `$defs`/`$ref`, collapsing depth >=3 nodes, and `prune_schema_compositions` (each pass runs only if the previous stays over budget; see `C34`). Confirmed `live-tested` on `codex-cli 0.178.0` (2026-12-23): a `7,269 B` tool schema was silently compacted to `1,376 B` with every parameter description stripped (including inside `$defs`) while retaining `required`/`type`/`enum`; namespaced MCP tools were emitted with `strict: false`, and even `< 5,000 B` schemas had `minimum`, `maximum`, and `minLength` stripped on the wire.

## Primary sources

Accessed **2026-12-18**:

- OpenAI: https://developers.openai.com/api/docs/guides/function-calling · https://developers.openai.com/api/docs/guides/structured-outputs · https://developers.openai.com/api/docs/guides/tools-tool-search · https://developers.openai.com/api/docs/guides/async-tool-calling
- Anthropic: https://platform.claude.com/docs/en/agents-and-tools/tool-use/strict-tool-use · https://platform.claude.com/docs/en/build-with-claude/structured-outputs · https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool
- Google Gemini & Vertex: https://ai.google.dev/api/generate-content · https://aistudio.google.com/docs/interactions-overview · https://docs.cloud.google.com/gemini/platform/models/tools/function-calling
- DeepSeek: https://api-docs.deepseek.com/guides/tool_calls/ · https://api-docs.deepseek.com/guides/responses_api/
- Cohere: https://docs.cohere.com/docs/tool-use-parameter-types · https://docs.cohere.com/docs/structured-outputs-json
- AWS Bedrock: https://docs.aws.amazon.com/bedrock/latest/userguide/structured-output.html
- xAI / Grok: https://docs.grok.com
- Fireworks: https://docs.fireworks.ai/guides/function-calling · https://docs.fireworks.ai/structured-responses/structured-response-formatting
- Mistral / Qwen / GLM / Kimi: https://docs.mistral.ai/api/endpoint/chat · https://www.alibabacloud.com/help/en/model-studio/qwen-structured-output · https://docs.z.ai/api-reference/llm/chat-completion · https://platform.kimi.ai/docs/guide/response_format
- OpenRouter: https://openrouter.ai/docs/guides/routing/auto-exacto (live Markdown: https://openrouter.ai/docs/guides/routing/auto-exacto.md · index: https://openrouter.ai/docs/llms.txt)
- Grammar backends: https://github.com/mlc-ai/xgrammar · https://github.com/guidance-ai/llguidance
- MCP `2026-07-28`: https://modelcontextprotocol.io/specification/2026-07-28/server/tools

## Not profiled yet

Groq, Together, GMI, and FriendliAI remain omitted from the normative matrix
until each row is split by API surface and pinned to primary evidence. An
OpenAI-compatible request envelope does not establish OpenAI strict-schema
behavior.
