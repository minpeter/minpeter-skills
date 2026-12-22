#!/usr/bin/env python3
"""Deterministic, zero-dependency linter for LLM / MCP tool catalogs.

Enforces core structural, security, and host-budget invariants from tool-schema-design:
  - Name pattern (^[a-zA-Z0-9_-]{1,64}$), type integrity, and uniqueness
  - Routing description presence, length budget, and non-use boundary advisory
  - C01 / C04 / C06: object root, explicit properties on no-arg tools, null/enum consistency,
                     recursive additionalProperties: false (including Draft 2020-12 subschemas)
  - C19 / C33: no external http(s)/file/urn/relative $ref/$id/$dynamicRef, no bare boolean
               schemas, required subset of properties (no duplicates), bounded nesting depth
  - C30: ANSI escape, bidi override/isolate, and zero-width control character detection
  - C34: per-tool normalized inputSchema byte budget (Codex compaction guard, default 5000 B)
  - C35: catalog-wide serialized byte budget (tools + instructions, default 65536 B) and
         optional --check-canonical key-ordering verification
  - C41: optional --protocol-version 2026-07-28 check for stateless tools/list envelopes
         (resultType, ttlMs, cacheScope)
  - Optional --samples <file.json> outputSchema sample conformance verification
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
EXTERNAL_URI_RE = re.compile(r"^(?:https?|file|urn):", re.IGNORECASE)
NON_USE_HINT_RE = re.compile(
    r"\b(?:do not use|don't use|not for|instead use|use .+ instead|never use)\b",
    re.IGNORECASE,
)
CONTROL_OR_BIDI_RE = re.compile(
    r"(?:\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b|[\u200b-\u200d\ufeff\u202a-\u202e\u2066-\u2069])"
)


def _check_control_chars(
    text: Any,
    *,
    tool_name: str,
    path: str,
    findings: List[Dict[str, str]],
) -> None:
    if isinstance(text, str) and CONTROL_OR_BIDI_RE.search(text):
        findings.append(
            {
                "tool": tool_name,
                "severity": "error",
                "code": "C30_CONTROL_OR_BIDI_CHARS",
                "path": path,
                "message": "Detected ANSI escape, zero-width, or bidi override control characters.",
            }
        )


def _extract_tools_and_instructions(
    doc: Any,
) -> Tuple[List[Any], str]:
    instructions = ""
    if isinstance(doc, list):
        return doc, ""
    if isinstance(doc, dict):
        if isinstance(doc.get("instructions"), str):
            instructions = doc["instructions"]
        if isinstance(doc.get("tools"), list):
            return doc["tools"], instructions
        result = doc.get("result")
        if isinstance(result, dict):
            if isinstance(result.get("instructions"), str) and not instructions:
                instructions = result["instructions"]
            if isinstance(result.get("tools"), list):
                return result["tools"], instructions
    raise ValueError(
        "Unsupported input shape: expected list of tools, {'tools': [...]}, or MCP tools/list JSON-RPC result."
    )


def _extract_tool_parts(
    tool: Dict[str, Any],
) -> Tuple[Any, Any, Any, Any, Any]:
    # Support MCP ({name, title, description, inputSchema, outputSchema}),
    # OpenAI ({type:'function', function:{name, description, parameters}}),
    # and Anthropic ({name, description, input_schema}).
    if isinstance(tool.get("function"), dict):
        fn = tool["function"]
        return (
            fn.get("name"),
            fn.get("description"),
            fn.get("parameters"),
            None,
            fn.get("title"),
        )
    schema = tool.get("inputSchema")
    if schema is None:
        schema = tool.get("input_schema")
    if schema is None:
        schema = tool.get("parameters")
    return (
        tool.get("name"),
        tool.get("description"),
        schema,
        tool.get("outputSchema"),
        tool.get("title"),
    )


def _is_external_ref(ref_key: str, val: str) -> bool:
    stripped = val.strip()
    if not stripped:
        return False
    if EXTERNAL_URI_RE.match(stripped):
        return True
    if ref_key in ("$ref", "$dynamicRef", "ref") and not stripped.startswith("#"):
        return True
    return False


def _walk_schema(
    node: Any,
    *,
    path: str,
    depth: int,
    max_depth: int,
    allow_open_objects: bool,
    findings: List[Dict[str, str]],
    tool_name: str,
    is_output: bool = False,
    inherited_props: Optional[Dict[str, Any]] = None,
) -> None:
    def _add(severity: str, code: str, message: str) -> None:
        findings.append(
            {
                "tool": tool_name,
                "severity": severity,
                "code": code,
                "path": path,
                "message": message,
            }
        )

    if isinstance(node, bool):
        _add("error", "C33_BARE_BOOLEAN_SCHEMA", "Bare boolean schema (true/false) is not portable.")
        return
    if not isinstance(node, dict):
        _add("error", "INVALID_SCHEMA_NODE", f"Expected JSON Schema object, got {type(node).__name__}.")
        return
    if depth > max_depth:
        _add("error", "C33_MAX_DEPTH_EXCEEDED", f"Schema nesting depth {depth} exceeds limit {max_depth}.")
        return

    for meta_key in ("description", "title"):
        if meta_key in node:
            _check_control_chars(
                node.get(meta_key),
                tool_name=tool_name,
                path=f"{path}/{meta_key}",
                findings=findings,
            )

    for ref_key in ("$ref", "$id", "$dynamicRef", "ref"):
        val = node.get(ref_key)
        if val is not None and not isinstance(val, str):
            _add("error", "INVALID_REF_TYPE", f"'{ref_key}' must be a string, got {type(val).__name__}.")
        elif isinstance(val, str):
            if _is_external_ref(ref_key, val):
                _add("error", "C19_EXTERNAL_REF", f"Forbidden external/non-local {ref_key} URI: {val}")
            elif "#/components/schemas/" in val:
                _add("warning", "OPENAPI_COMPONENT_REF", f"Non-portable OpenAPI ref {val}; prefer root $defs.")

    node_type = node.get("type")

    # C04: check null vs enum consistency
    if "enum" in node:
        enum_vals = node.get("enum")
        if not isinstance(enum_vals, list) or len(enum_vals) == 0:
            _add("error", "INVALID_ENUM", "'enum' must be a non-empty array.")
        else:
            for idx, ev in enumerate(enum_vals):
                _check_control_chars(ev, tool_name=tool_name, path=f"{path}/enum/{idx}", findings=findings)
            type_allows_null = (
                node_type == "null"
                or (isinstance(node_type, list) and "null" in node_type)
                or node.get("nullable") is True
            )
            enum_has_null = any(v is None for v in enum_vals)
            if node_type is not None and type_allows_null != enum_has_null:
                _add(
                    "warning",
                    "C04_NULL_ENUM_MISMATCH",
                    "Nullability in 'type' does not match presence of null in 'enum'.",
                )

    is_object = (
        node_type == "object"
        or (isinstance(node_type, list) and "object" in node_type)
        or "properties" in node
        or "required" in node
        or "additionalProperties" in node
        or "patternProperties" in node
    )
    if is_object:
        props = node.get("properties")
        if props is None and path == "$" and not is_output:
            _add(
                "warning",
                "C01_MISSING_EMPTY_PROPERTIES",
                "Root object omits 'properties'; include 'properties': {} for consistent no-arg handling.",
            )
        if props is not None and not isinstance(props, dict):
            _add("error", "INVALID_PROPERTIES", "'properties' must be an object mapping field names to schemas.")
            props = {}
        props = props or {}
        effective_props = {**(inherited_props or {}), **props}
        is_presence_only_branch = (
            inherited_props is not None
            and "properties" not in node
            and node_type is None
            and "additionalProperties" not in node
            and "patternProperties" not in node
        )

        req = node.get("required")
        if req is not None:
            if not isinstance(req, list):
                _add("error", "INVALID_REQUIRED", "'required' must be an array of property names.")
            else:
                seen_req = set()
                for item in req:
                    if not isinstance(item, str):
                        _add("error", "INVALID_REQUIRED_ITEM", f"Non-string entry in required: {item!r}")
                        continue
                    if item in seen_req:
                        _add("error", "DUPLICATE_REQUIRED", f"Duplicate entry in required: {item}")
                    seen_req.add(item)
                    if item not in effective_props:
                        _add("error", "REQUIRED_NOT_IN_PROPERTIES", f"required field '{item}' is missing from properties.")

        ap_present = "additionalProperties" in node
        ap = node.get("additionalProperties")
        if ap_present and not isinstance(ap, (bool, dict)):
            _add(
                "error",
                "INVALID_ADDITIONAL_PROPERTIES",
                f"'additionalProperties' must be a boolean or schema object, got {type(ap).__name__}.",
            )
        else:
            if not allow_open_objects and not is_output and not is_presence_only_branch:
                if ap is None:
                    _add(
                        "error",
                        "C06_UNCLOSED_OBJECT",
                        "Missing 'additionalProperties: false' on object schema.",
                    )
                elif ap is True or isinstance(ap, dict):
                    _add(
                        "warning",
                        "C07_OPEN_OBJECT",
                        "Intentionally open object (additionalProperties != false); verify target strict-mode policy.",
                    )
            if isinstance(ap, dict):
                _walk_schema(
                    ap,
                    path=f"{path}/additionalProperties",
                    depth=depth + 1,
                    max_depth=max_depth,
                    allow_open_objects=allow_open_objects,
                    findings=findings,
                    tool_name=tool_name,
                    is_output=is_output,
                )

        for prop_name, prop_schema in props.items():
            _check_control_chars(prop_name, tool_name=tool_name, path=f"{path}/properties/{prop_name}", findings=findings)
            _walk_schema(
                prop_schema,
                path=f"{path}/properties/{prop_name}",
                depth=depth + 1,
                max_depth=max_depth,
                allow_open_objects=allow_open_objects,
                findings=findings,
                tool_name=tool_name,
                is_output=is_output,
            )

        for map_key in ("patternProperties", "dependentSchemas"):
            if map_key in node:
                submap = node.get(map_key)
                if not isinstance(submap, dict):
                    _add("error", "INVALID_SUBSCHEMA_MAP", f"'{map_key}' must be an object mapping keys to schemas.")
                else:
                    for sk, sv in submap.items():
                        _walk_schema(
                            sv,
                            path=f"{path}/{map_key}/{sk}",
                            depth=depth + 1,
                            max_depth=max_depth,
                            allow_open_objects=allow_open_objects,
                            findings=findings,
                            tool_name=tool_name,
                            is_output=is_output,
                        )

    if node_type == "array" or (isinstance(node_type, list) and "array" in node_type) or "items" in node:
        items = node.get("items")
        if items is None:
            _add("error", "INV4_ARRAY_MISSING_ITEMS", "Array schema must declare a single schema-valued 'items'.")
        elif isinstance(items, list):
            _add("error", "INV4_TUPLE_ITEMS", "Tuple-valued 'items' array is not portable; use one schema object.")
        else:
            _walk_schema(
                items,
                path=f"{path}/items",
                depth=depth + 1,
                max_depth=max_depth,
                allow_open_objects=allow_open_objects,
                findings=findings,
                tool_name=tool_name,
                is_output=is_output,
            )

    if "prefixItems" in node:
        prefix = node.get("prefixItems")
        if not isinstance(prefix, list) or len(prefix) == 0:
            _add("error", "INVALID_PREFIX_ITEMS", "'prefixItems' must be a non-empty array of schemas.")
        else:
            for idx, item_schema in enumerate(prefix):
                _walk_schema(
                    item_schema,
                    path=f"{path}/prefixItems/{idx}",
                    depth=depth + 1,
                    max_depth=max_depth,
                    allow_open_objects=allow_open_objects,
                    findings=findings,
                    tool_name=tool_name,
                    is_output=is_output,
                )

    for single_key in ("contains", "propertyNames", "not", "if", "then", "else"):
        if single_key in node:
            _walk_schema(
                node.get(single_key),
                path=f"{path}/{single_key}",
                depth=depth + 1,
                max_depth=max_depth,
                allow_open_objects=allow_open_objects,
                findings=findings,
                tool_name=tool_name,
                is_output=is_output,
            )

    branch_parent_props = node.get("properties") if isinstance(node.get("properties"), dict) else inherited_props
    for comp_key in ("anyOf", "oneOf", "allOf"):
        if comp_key in node:
            branches = node.get(comp_key)
            if not isinstance(branches, list) or len(branches) == 0:
                _add("error", "INVALID_COMPOSITION", f"'{comp_key}' must be a non-empty array of schemas.")
            else:
                for idx, branch in enumerate(branches):
                    _walk_schema(
                        branch,
                        path=f"{path}/{comp_key}/{idx}",
                        depth=depth + 1,
                        max_depth=max_depth,
                        allow_open_objects=allow_open_objects,
                        findings=findings,
                        tool_name=tool_name,
                        is_output=is_output,
                        inherited_props=branch_parent_props,
                    )

    for defs_key in ("$defs", "definitions", "defs"):
        if defs_key in node:
            defs = node.get(defs_key)
            if not isinstance(defs, dict):
                _add("error", "INVALID_DEFS", f"'{defs_key}' must be an object mapping names to schemas.")
            else:
                for def_name, def_schema in defs.items():
                    _walk_schema(
                        def_schema,
                        path=f"{path}/{defs_key}/{def_name}",
                        depth=depth + 1,
                        max_depth=max_depth,
                        allow_open_objects=allow_open_objects,
                        findings=findings,
                        tool_name=tool_name,
                        is_output=is_output,
                    )


def _matches_json_type(val: Any, expected: Any) -> bool:
    if isinstance(expected, list):
        return any(_matches_json_type(val, t) for t in expected)
    if expected == "null":
        return val is None
    if expected == "boolean":
        return isinstance(val, bool)
    if expected == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if expected == "string":
        return isinstance(val, str)
    if expected == "array":
        return isinstance(val, list)
    if expected == "object":
        return isinstance(val, dict)
    return True


def _validate_sample_against_schema(
    sample: Any,
    schema: Dict[str, Any],
    *,
    path: str,
    errors: List[str],
) -> None:
    if not isinstance(schema, dict):
        return
    expected_type = schema.get("type")
    if expected_type is not None and not _matches_json_type(sample, expected_type):
        errors.append(
            f"{path}: expected type {expected_type!r}, got {type(sample).__name__} ({sample!r})"
        )
        return
    if "enum" in schema and isinstance(schema["enum"], list):
        if sample not in schema["enum"]:
            errors.append(f"{path}: value {sample!r} not in enum {schema['enum']!r}")
    if isinstance(sample, dict):
        props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        for req_key in schema.get("required") or []:
            if req_key not in sample:
                errors.append(f"{path}: missing required key {req_key!r}")
        ap = schema.get("additionalProperties")
        for k, v in sample.items():
            if k in props and isinstance(props[k], dict):
                _validate_sample_against_schema(v, props[k], path=f"{path}/{k}", errors=errors)
            elif ap is False:
                errors.append(f"{path}/{k}: unexpected additional property")
            elif isinstance(ap, dict):
                _validate_sample_against_schema(v, ap, path=f"{path}/{k}", errors=errors)
    elif isinstance(sample, list):
        items_schema = schema.get("items")
        if isinstance(items_schema, dict):
            for idx, item in enumerate(sample):
                _validate_sample_against_schema(item, items_schema, path=f"{path}/{idx}", errors=errors)


def _is_canonical_key_order(obj: Any) -> bool:
    if isinstance(obj, dict):
        keys = list(obj.keys())
        if keys != sorted(keys):
            return False
        return all(_is_canonical_key_order(v) for v in obj.values())
    if isinstance(obj, list):
        return all(_is_canonical_key_order(item) for item in obj)
    return True


def lint_catalog(
    doc: Any,
    *,
    codex_budget_bytes: int = 5000,
    catalog_budget_bytes: int = 65536,
    max_depth: int = 10,
    max_desc_chars: int = 700,
    allow_open_objects: bool = False,
    check_canonical: bool = False,
    protocol_version: Optional[str] = None,
    samples: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    raw_tools, instructions = _extract_tools_and_instructions(doc)
    findings: List[Dict[str, str]] = []
    seen_names: set = set()
    tool_metrics: List[Dict[str, Any]] = []
    valid_tools: List[Dict[str, Any]] = []
    output_schemas_by_name: Dict[str, Dict[str, Any]] = {}

    if protocol_version == "2026-07-28":
        envelope = doc.get("result") if isinstance(doc, dict) and isinstance(doc.get("result"), dict) else doc
        if not isinstance(envelope, dict):
            findings.append(
                {
                    "tool": "<catalog>",
                    "severity": "error",
                    "code": "C41_MISSING_2026_ENVELOPE",
                    "path": "$",
                    "message": "MCP 2026-07-28 tools/list response must be an object with resultType, ttlMs, and cacheScope.",
                }
            )
        else:
            if envelope.get("resultType") != "complete":
                findings.append(
                    {
                        "tool": "<catalog>",
                        "severity": "error",
                        "code": "C41_MISSING_RESULT_TYPE",
                        "path": "$/resultType",
                        "message": "MCP 2026-07-28 tools/list response must include resultType: 'complete'.",
                    }
                )
            ttl = envelope.get("ttlMs")
            if not isinstance(ttl, int) or isinstance(ttl, bool) or ttl <= 0:
                findings.append(
                    {
                        "tool": "<catalog>",
                        "severity": "error",
                        "code": "C41_INVALID_TTL_MS",
                        "path": "$/ttlMs",
                        "message": "MCP 2026-07-28 tools/list response must include a positive integer ttlMs.",
                    }
                )
            if envelope.get("cacheScope") not in ("public", "private"):
                findings.append(
                    {
                        "tool": "<catalog>",
                        "severity": "error",
                        "code": "C41_INVALID_CACHE_SCOPE",
                        "path": "$/cacheScope",
                        "message": "MCP 2026-07-28 tools/list response must include cacheScope ('public' or 'private').",
                    }
                )

    if instructions:
        _check_control_chars(instructions, tool_name="<catalog>", path="$/instructions", findings=findings)

    if check_canonical and not _is_canonical_key_order(doc):
        findings.append(
            {
                "tool": "<catalog>",
                "severity": "warning",
                "code": "C35_NON_CANONICAL_ORDER",
                "path": "$",
                "message": "Input catalog JSON object keys are not canonically sorted (risk of prompt-cache churn).",
            }
        )

    for idx, tool in enumerate(raw_tools):
        if not isinstance(tool, dict):
            findings.append(
                {
                    "tool": f"<tool[{idx}]>",
                    "severity": "error",
                    "code": "INVALID_TOOL_ENTRY",
                    "path": f"$/tools/{idx}",
                    "message": f"Tool entry must be a JSON object, got {type(tool).__name__}.",
                }
            )
            continue

        valid_tools.append(tool)
        raw_name, raw_desc, input_schema, output_schema, raw_title = _extract_tool_parts(tool)

        if raw_name is None:
            name = ""
        elif not isinstance(raw_name, str):
            name = ""
            findings.append(
                {
                    "tool": f"<tool[{idx}]>",
                    "severity": "error",
                    "code": "INVALID_NAME_TYPE",
                    "path": "$/name",
                    "message": f"Tool name must be a string, got {type(raw_name).__name__}.",
                }
            )
        else:
            name = raw_name

        label = name or f"<tool[{idx}]>"

        if raw_title is not None:
            _check_control_chars(raw_title, tool_name=label, path="$/title", findings=findings)

        if not name:
            if raw_name is None or raw_name == "":
                findings.append({"tool": label, "severity": "error", "code": "MISSING_NAME", "path": "$", "message": "Tool name is empty."})
        else:
            _check_control_chars(name, tool_name=label, path="$/name", findings=findings)
            if not NAME_RE.match(name):
                findings.append({"tool": label, "severity": "error", "code": "INVALID_NAME", "path": "$", "message": f"Name '{name}' violates ^[a-zA-Z0-9_-]{{1,64}}$."})
            if name in seen_names:
                findings.append({"tool": label, "severity": "error", "code": "DUPLICATE_NAME", "path": "$", "message": f"Duplicate tool name '{name}'."})
            seen_names.add(name)

        if raw_desc is None:
            desc = ""
            findings.append({"tool": label, "severity": "error", "code": "MISSING_DESCRIPTION", "path": "$", "message": "Tool description is empty."})
        elif not isinstance(raw_desc, str):
            desc = ""
            findings.append(
                {
                    "tool": label,
                    "severity": "error",
                    "code": "INVALID_DESCRIPTION_TYPE",
                    "path": "$/description",
                    "message": f"Tool description must be a string, got {type(raw_desc).__name__}.",
                }
            )
        else:
            desc = raw_desc
            _check_control_chars(desc, tool_name=label, path="$/description", findings=findings)
            if not desc.strip():
                findings.append({"tool": label, "severity": "error", "code": "MISSING_DESCRIPTION", "path": "$", "message": "Tool description is empty."})
            else:
                if len(desc) > max_desc_chars:
                    findings.append({"tool": label, "severity": "warning", "code": "LONG_DESCRIPTION", "path": "$", "message": f"Description is {len(desc)} chars (~{len(desc)//4} tokens); target ~100 tokens."})
                if len(raw_tools) >= 4 and not NON_USE_HINT_RE.search(desc):
                    findings.append({"tool": label, "severity": "info", "code": "NO_BOUNDARY_HINT", "path": "$", "message": "Consider adding an explicit 'Do not use for X; use Y instead' routing boundary."})

        schema_bytes = 0
        if input_schema is None:
            findings.append({"tool": label, "severity": "error", "code": "MISSING_INPUT_SCHEMA", "path": "$", "message": "Tool is missing inputSchema/parameters."})
        elif not isinstance(input_schema, dict):
            findings.append({"tool": label, "severity": "error", "code": "C01_NON_OBJECT_ROOT", "path": "$", "message": "inputSchema must be a JSON Schema object."})
        else:
            if input_schema.get("type") != "object":
                findings.append({"tool": label, "severity": "error", "code": "C01_ROOT_NOT_OBJECT", "path": "$", "message": f"Root inputSchema type must be 'object', got {input_schema.get('type')!r}."})
            _walk_schema(
                input_schema,
                path="$",
                depth=0,
                max_depth=max_depth,
                allow_open_objects=allow_open_objects,
                findings=findings,
                tool_name=label,
                is_output=False,
            )
            canonical_input = json.dumps(input_schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            schema_bytes = len(canonical_input)
            if codex_budget_bytes > 0 and schema_bytes > codex_budget_bytes:
                findings.append(
                    {
                        "tool": label,
                        "severity": "warning",
                        "code": "C34_CODEX_COMPACTION_RISK",
                        "path": "$",
                        "message": f"Normalized inputSchema is {schema_bytes} bytes (> {codex_budget_bytes}B Codex compaction threshold).",
                    }
                )

        if output_schema is not None:
            if not isinstance(output_schema, dict):
                findings.append({"tool": label, "severity": "error", "code": "OUTPUT_SCHEMA_ROOT_NOT_OBJECT", "path": "$output", "message": "outputSchema must be a JSON Schema object."})
            else:
                if output_schema.get("type") != "object":
                    findings.append({"tool": label, "severity": "error", "code": "OUTPUT_SCHEMA_ROOT_NOT_OBJECT", "path": "$output", "message": f"Root outputSchema type must be 'object', got {output_schema.get('type')!r}."})
                if name:
                    output_schemas_by_name[name] = output_schema
                _walk_schema(
                    output_schema,
                    path="$output",
                    depth=0,
                    max_depth=max_depth,
                    allow_open_objects=True,
                    findings=findings,
                    tool_name=label,
                    is_output=True,
                )

        tool_metrics.append(
            {
                "name": label,
                "description_chars": len(desc),
                "input_schema_bytes": schema_bytes,
                "has_output_schema": output_schema is not None,
            }
        )

    if isinstance(samples, dict):
        for tool_name, sample_val in samples.items():
            out_schema = output_schemas_by_name.get(tool_name)
            if out_schema is None:
                continue
            sample_list = sample_val if isinstance(sample_val, list) else [sample_val]
            for s_idx, sample_obj in enumerate(sample_list):
                sample_errors: List[str] = []
                _validate_sample_against_schema(sample_obj, out_schema, path=f"$sample[{s_idx}]", errors=sample_errors)
                for err_msg in sample_errors:
                    findings.append(
                        {
                            "tool": tool_name,
                            "severity": "error",
                            "code": "OUTPUT_SAMPLE_MISMATCH",
                            "path": "$output",
                            "message": err_msg,
                        }
                    )

    canonical_catalog = json.dumps(valid_tools, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    instructions_bytes = len(instructions.encode("utf-8")) if instructions else 0
    catalog_bytes = len(canonical_catalog) + instructions_bytes
    if catalog_budget_bytes > 0 and catalog_bytes > catalog_budget_bytes:
        findings.append(
            {
                "tool": "<catalog>",
                "severity": "error",
                "code": "C35_CATALOG_BUDGET_EXCEEDED",
                "path": "$",
                "message": f"Serialized catalog + instructions is {catalog_bytes} bytes (> {catalog_budget_bytes}B budget).",
            }
        )

    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    infos = sum(1 for f in findings if f["severity"] == "info")
    return {
        "tool_count": len(valid_tools),
        "catalog_bytes": catalog_bytes,
        "instructions_bytes": instructions_bytes,
        "summary": {"errors": errors, "warnings": warnings, "infos": infos},
        "tools": tool_metrics,
        "findings": findings,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Lint LLM / MCP tool schemas against tool-schema-design invariants.")
    parser.add_argument("input", help="Path to JSON file (tools/list or tool array), or '-' for stdin.")
    parser.add_argument("--codex-budget", type=int, default=5000, help="Per-tool inputSchema byte budget (C34, default 5000).")
    parser.add_argument("--catalog-budget", type=int, default=65536, help="Total catalog + instructions byte budget (C35, default 65536).")
    parser.add_argument("--max-depth", type=int, default=10, help="Max schema nesting depth (C33, default 10).")
    parser.add_argument("--max-desc-chars", type=int, default=700, help="Advisory description length ceiling in chars.")
    parser.add_argument("--allow-open-objects", action="store_true", help="Do not fail on missing additionalProperties: false.")
    parser.add_argument("--check-canonical", action="store_true", help="Warn if input JSON object keys are not canonically sorted (C35).")
    parser.add_argument("--protocol-version", default=None, choices=["2025-11-25", "2026-07-28"], help="Optional MCP protocol version envelope checks (e.g. 2026-07-28 C41).")
    parser.add_argument("--samples", default=None, help="Optional JSON file mapping tool names to sample response payload(s) validated against outputSchema.")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Output machine-readable JSON.")
    parser.add_argument("--fail-on-warning", action="store_true", help="Exit 1 on warnings as well as errors.")
    args = parser.parse_args(argv)

    raw = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
    doc = json.loads(raw)
    samples_doc = json.loads(Path(args.samples).read_text(encoding="utf-8")) if args.samples else None
    report = lint_catalog(
        doc,
        codex_budget_bytes=args.codex_budget,
        catalog_budget_bytes=args.catalog_budget,
        max_depth=args.max_depth,
        max_desc_chars=args.max_desc_chars,
        allow_open_objects=args.allow_open_objects,
        check_canonical=args.check_canonical,
        protocol_version=args.protocol_version,
        samples=samples_doc,
    )

    if args.as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        s = report["summary"]
        print(
            f"Linted {report['tool_count']} tools ({report['catalog_bytes']} bytes): "
            f"{s['errors']} errors, {s['warnings']} warnings, {s['infos']} info"
        )
        for f in report["findings"]:
            print(f"  [{f['severity'].upper()}] {f['tool']} {f['path']} ({f['code']}): {f['message']}")

    if report["summary"]["errors"] > 0:
        return 1
    if args.fail_on_warning and report["summary"]["warnings"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
