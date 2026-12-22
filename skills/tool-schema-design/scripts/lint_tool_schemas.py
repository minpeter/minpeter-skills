#!/usr/bin/env python3
"""Deterministic, zero-dependency linter for LLM / MCP tool catalogs.

Enforces core structural & host-budget invariants from tool-schema-design:
  - Name pattern (^[a-zA-Z0-9_-]{1,64}$) and uniqueness
  - Routing description presence, length budget, and non-use boundary advisory
  - C01 / C06: object root, explicit properties on no-arg tools, recursive additionalProperties: false
  - C19 / C33: no external http(s)/file $ref or $id, no bare boolean schemas,
               required subset of properties (no duplicates), bounded nesting depth
  - C34: per-tool normalized inputSchema byte budget (Codex compaction guard, default 5000 B)
  - C35: catalog-wide serialized byte budget (default 65536 B) and deterministic key sorting
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
EXTERNAL_URI_RE = re.compile(r"^(?:https?|file)://", re.IGNORECASE)
NON_USE_HINT_RE = re.compile(
    r"\b(?:do not use|don't use|not for|instead use|use .+ instead|never use)\b",
    re.IGNORECASE,
)


def _extract_tools(doc: Any) -> List[Dict[str, Any]]:
    if isinstance(doc, list):
        return [t for t in doc if isinstance(t, dict)]
    if isinstance(doc, dict):
        if isinstance(doc.get("tools"), list):
            return [t for t in doc["tools"] if isinstance(t, dict)]
        result = doc.get("result")
        if isinstance(result, dict) and isinstance(result.get("tools"), list):
            return [t for t in result["tools"] if isinstance(t, dict)]
    raise ValueError(
        "Unsupported input shape: expected list of tools, {'tools': [...]}, or MCP tools/list JSON-RPC result."
    )


def _extract_tool_parts(tool: Dict[str, Any]) -> Tuple[str, str, Any, Any]:
    # Support MCP ({name, description, inputSchema, outputSchema}),
    # OpenAI ({type:'function', function:{name, description, parameters}}),
    # and Anthropic ({name, description, input_schema}).
    if isinstance(tool.get("function"), dict):
        fn = tool["function"]
        return (
            str(fn.get("name") or ""),
            str(fn.get("description") or ""),
            fn.get("parameters"),
            None,
        )
    schema = tool.get("inputSchema")
    if schema is None:
        schema = tool.get("input_schema")
    if schema is None:
        schema = tool.get("parameters")
    return (
        str(tool.get("name") or ""),
        str(tool.get("description") or ""),
        schema,
        tool.get("outputSchema"),
    )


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

    for ref_key in ("$ref", "$id", "ref"):
        val = node.get(ref_key)
        if isinstance(val, str) and EXTERNAL_URI_RE.match(val.strip()):
            _add("error", "C19_EXTERNAL_REF", f"Forbidden external {ref_key} URI: {val}")
        elif isinstance(val, str) and "#/components/schemas/" in val:
            _add("warning", "OPENAPI_COMPONENT_REF", f"Non-portable OpenAPI ref {val}; prefer root $defs.")

    node_type = node.get("type")
    is_object = (
        node_type == "object"
        or (isinstance(node_type, list) and "object" in node_type)
        or "properties" in node
    )
    if is_object:
        props = node.get("properties")
        if props is None and path == "$":
            _add(
                "warning",
                "C01_MISSING_EMPTY_PROPERTIES",
                "Root object omits 'properties'; include 'properties': {} for consistent no-arg handling.",
            )
        if props is not None and not isinstance(props, dict):
            _add("error", "INVALID_PROPERTIES", "'properties' must be an object mapping field names to schemas.")
            props = {}
        props = props or {}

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
                    if item not in props:
                        _add("error", "REQUIRED_NOT_IN_PROPERTIES", f"required field '{item}' is missing from properties.")

        if not allow_open_objects and not is_output:
            ap = node.get("additionalProperties")
            if ap is not False:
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

        for prop_name, prop_schema in props.items():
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

    for comp_key in ("anyOf", "oneOf", "allOf"):
        branches = node.get(comp_key)
        if isinstance(branches, list):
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
                )

    for defs_key in ("$defs", "definitions"):
        defs = node.get(defs_key)
        if isinstance(defs, dict):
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


def lint_catalog(
    doc: Any,
    *,
    codex_budget_bytes: int = 5000,
    catalog_budget_bytes: int = 65536,
    max_depth: int = 10,
    max_desc_chars: int = 700,
    allow_open_objects: bool = False,
) -> Dict[str, Any]:
    tools = _extract_tools(doc)
    findings: List[Dict[str, str]] = []
    seen_names: set = set()
    tool_metrics: List[Dict[str, Any]] = []

    for idx, tool in enumerate(tools):
        name, desc, input_schema, output_schema = _extract_tool_parts(tool)
        label = name or f"<tool[{idx}]>"

        if not name:
            findings.append({"tool": label, "severity": "error", "code": "MISSING_NAME", "path": "$", "message": "Tool name is empty."})
        else:
            if not NAME_RE.match(name):
                findings.append({"tool": label, "severity": "error", "code": "INVALID_NAME", "path": "$", "message": f"Name '{name}' violates ^[a-zA-Z0-9_-]{{1,64}}$."})
            if name in seen_names:
                findings.append({"tool": label, "severity": "error", "code": "DUPLICATE_NAME", "path": "$", "message": f"Duplicate tool name '{name}'."})
            seen_names.add(name)

        if not desc.strip():
            findings.append({"tool": label, "severity": "error", "code": "MISSING_DESCRIPTION", "path": "$", "message": "Tool description is empty."})
        else:
            if len(desc) > max_desc_chars:
                findings.append({"tool": label, "severity": "warning", "code": "LONG_DESCRIPTION", "path": "$", "message": f"Description is {len(desc)} chars (~{len(desc)//4} tokens); target ~100 tokens."})
            if len(tools) >= 4 and not NON_USE_HINT_RE.search(desc):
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

    canonical_catalog = json.dumps(tools, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    catalog_bytes = len(canonical_catalog)
    if catalog_budget_bytes > 0 and catalog_bytes > catalog_budget_bytes:
        findings.append(
            {
                "tool": "<catalog>",
                "severity": "error",
                "code": "C35_CATALOG_BUDGET_EXCEEDED",
                "path": "$",
                "message": f"Serialized catalog is {catalog_bytes} bytes (> {catalog_budget_bytes}B budget).",
            }
        )

    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    infos = sum(1 for f in findings if f["severity"] == "info")
    return {
        "tool_count": len(tools),
        "catalog_bytes": catalog_bytes,
        "summary": {"errors": errors, "warnings": warnings, "infos": infos},
        "tools": tool_metrics,
        "findings": findings,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Lint LLM / MCP tool schemas against tool-schema-design invariants.")
    parser.add_argument("input", help="Path to JSON file (tools/list or tool array), or '-' for stdin.")
    parser.add_argument("--codex-budget", type=int, default=5000, help="Per-tool inputSchema byte budget (C34, default 5000).")
    parser.add_argument("--catalog-budget", type=int, default=65536, help="Total catalog byte budget (C35, default 65536).")
    parser.add_argument("--max-depth", type=int, default=10, help="Max schema nesting depth (C33, default 10).")
    parser.add_argument("--max-desc-chars", type=int, default=700, help="Advisory description length ceiling in chars.")
    parser.add_argument("--allow-open-objects", action="store_true", help="Do not fail on missing additionalProperties: false.")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Output machine-readable JSON.")
    parser.add_argument("--fail-on-warning", action="store_true", help="Exit 1 on warnings as well as errors.")
    args = parser.parse_args(argv)

    raw = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
    doc = json.loads(raw)
    report = lint_catalog(
        doc,
        codex_budget_bytes=args.codex_budget,
        catalog_budget_bytes=args.catalog_budget,
        max_depth=args.max_depth,
        max_desc_chars=args.max_desc_chars,
        allow_open_objects=args.allow_open_objects,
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
