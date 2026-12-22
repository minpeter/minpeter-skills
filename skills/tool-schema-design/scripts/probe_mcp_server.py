#!/usr/bin/env python3
"""Active, zero-dependency stdio MCP server probe for CI and local verification.

Spawns a stdio MCP server and verifies live wire invariants from tool-schema-design:
  - Handshake (`initialize`) + optional `server/discover`
  - C41: MCP 2026-07-28 envelope validation (`resultType`, `ttlMs`, `cacheScope`)
         and `-32022` rejection on unknown protocol versions
  - C35: Byte-identical canonical `tools/list` stability across back-to-back calls
  - C34 / C35 / C01 / C06 / C19 / C30 / C33: delegates catalog checks to lint_tool_schemas.py
  - Optional C01 safe read-only probe: invokes readOnlyHint no-arg tools with `arguments: null`
  - Optional C42 security probes: hidden-tool dispatch denial & CLI `--flag` smuggling block

Usage:
  python3 probe_mcp_server.py -- <mcp-server-cmd> [args...]
  python3 probe_mcp_server.py --protocol-version 2026-07-28 --probe-null-noarg -- <cmd...>
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_LINT_PATH = Path(__file__).with_name("lint_tool_schemas.py")
_LINT_SPEC = importlib.util.spec_from_file_location("lint_tool_schemas", _LINT_PATH)
assert _LINT_SPEC and _LINT_SPEC.loader
lint_mod = importlib.util.module_from_spec(_LINT_SPEC)
_LINT_SPEC.loader.exec_module(lint_mod)


def _canonical_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


class StdioRpcClient:
    """Minimal line-delimited JSON-RPC 2.0 client over stdio."""

    def __init__(self, cmd: List[str], *, timeout_s: float = 10.0) -> None:
        self.cmd = cmd
        self.timeout_s = timeout_s
        self.proc: Optional[subprocess.Popen[bytes]] = None
        self._responses: Dict[str, Any] = {}
        self._stderr_chunks: List[str] = []
        self._cond = threading.Condition()
        self._closed = False
        self._next_id = 1

    def __enter__(self) -> "StdioRpcClient":
        self.proc = subprocess.Popen(
            self.cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._stderr_reader, daemon=True).start()
        return self

    def _stderr_reader(self) -> None:
        assert self.proc and self.proc.stderr
        try:
            total = 0
            for chunk in iter(lambda: self.proc.stderr.read(512), b""):
                if total < 2048:
                    text = chunk.decode("utf-8", errors="replace")
                    self._stderr_chunks.append(text[: 2048 - total])
                    total += len(text)
        except OSError:
            pass

    def _reader(self) -> None:
        assert self.proc and self.proc.stdout
        try:
            for raw_line in self.proc.stdout:
                try:
                    msg = json.loads(raw_line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                if isinstance(msg, dict) and msg.get("id") is not None:
                    key = json.dumps(msg["id"], sort_keys=True)
                    with self._cond:
                        self._responses[key] = msg
                        self._cond.notify_all()
        finally:
            with self._cond:
                self._closed = True
                self._cond.notify_all()

    def call(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        assert self.proc and self.proc.stdin
        req_id = self._next_id
        self._next_id += 1
        key = json.dumps(req_id, sort_keys=True)
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        self.proc.stdin.write(line)
        self.proc.stdin.flush()

        deadline = time.monotonic() + self.timeout_s
        with self._cond:
            while key not in self._responses:
                if self._closed:
                    err_tail = "".join(self._stderr_chunks).strip()
                    suffix = f"; stderr: {err_tail}" if err_tail else ""
                    raise RuntimeError(
                        f"MCP server exited before responding to {method} (id={req_id}){suffix}"
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Timed out waiting for {method} (id={req_id})")
                self._cond.wait(timeout=remaining)
            return self._responses.pop(key)

    def __exit__(self, *_: Any) -> None:
        if self.proc is not None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2.0)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass


def _is_denied_response(resp: Dict[str, Any]) -> bool:
    if isinstance(resp.get("error"), dict):
        return True
    res = resp.get("result")
    return isinstance(res, dict) and res.get("isError") is True


def _is_readonly_noarg_tool(tool: Dict[str, Any]) -> bool:
    ann = tool.get("annotations")
    if not isinstance(ann, dict) or ann.get("readOnlyHint") is not True:
        return False
    schema = tool.get("inputSchema")
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return False
    req = schema.get("required")
    props = schema.get("properties")
    return (not req) and (not props)


def evaluate_probe_session(
    *,
    list_res_1: Dict[str, Any],
    list_res_2: Dict[str, Any],
    discover_res: Optional[Dict[str, Any]] = None,
    bad_version_res: Optional[Dict[str, Any]] = None,
    null_noarg_results: Optional[List[Tuple[str, Dict[str, Any]]]] = None,
    hidden_tool_results: Optional[List[Tuple[str, Dict[str, Any]]]] = None,
    flag_smuggle_results: Optional[List[Tuple[str, str, Dict[str, Any]]]] = None,
    protocol_version: Optional[str] = None,
    codex_budget_bytes: int = 5000,
    catalog_budget_bytes: int = 65536,
    allow_open_objects: bool = False,
) -> Dict[str, Any]:
    """Pure evaluator over recorded RPC responses (easy to unit test offline)."""
    checks: List[Dict[str, Any]] = []

    def add_check(code: str, ok: bool, detail: str, severity: str = "error") -> None:
        checks.append({"code": code, "ok": ok, "severity": severity, "detail": detail})

    tools_1 = list_res_1.get("result", {}).get("tools") if isinstance(list_res_1.get("result"), dict) else None
    tools_2 = list_res_2.get("result", {}).get("tools") if isinstance(list_res_2.get("result"), dict) else None

    if not isinstance(tools_1, list):
        add_check("TOOLS_LIST_VALID", False, "tools/list did not return a result.tools array.")
        lint_report: Dict[str, Any] = {"tool_count": 0, "catalog_bytes": 0, "summary": {"errors": 1, "warnings": 0, "infos": 0}, "findings": []}
    else:
        add_check("TOOLS_LIST_VALID", True, f"Returned {len(tools_1)} tools.")
        h1 = _canonical_hash(tools_1)
        h2 = _canonical_hash(tools_2) if isinstance(tools_2, list) else "invalid"
        raw_same = json.dumps(list_res_1.get("result"), ensure_ascii=False) == json.dumps(
            list_res_2.get("result"), ensure_ascii=False
        )
        add_check(
            "C35_CANONICAL_STABILITY",
            h1 == h2 and raw_same,
            f"Back-to-back tools/list hash={h1} (identical={raw_same}).",
        )
        lint_report = lint_mod.lint_catalog(
            list_res_1,
            codex_budget_bytes=codex_budget_bytes,
            catalog_budget_bytes=catalog_budget_bytes,
            allow_open_objects=allow_open_objects,
            protocol_version=protocol_version,
        )
        add_check(
            "LINT_CATALOG",
            lint_report["summary"]["errors"] == 0,
            f"Lint summary: {lint_report['summary']['errors']} errors, {lint_report['summary']['warnings']} warnings ({lint_report['catalog_bytes']} bytes).",
        )

    if protocol_version == "2026-07-28":
        if discover_res is not None:
            dres = discover_res.get("result") if isinstance(discover_res.get("result"), dict) else {}
            ok_disc = (
                dres.get("resultType") == "complete"
                and isinstance(dres.get("supportedVersions"), list)
                and "2026-07-28" in dres.get("supportedVersions", [])
                and dres.get("cacheScope") in ("public", "private")
            )
            add_check(
                "C41_SERVER_DISCOVER",
                ok_disc,
                f"server/discover resultType={dres.get('resultType')!r}, cacheScope={dres.get('cacheScope')!r}, versions={dres.get('supportedVersions')!r}.",
            )
        if bad_version_res is not None:
            err = bad_version_res.get("error") if isinstance(bad_version_res.get("error"), dict) else {}
            ok_ver = err.get("code") == -32022
            add_check(
                "C41_UNKNOWN_VERSION_GATE",
                ok_ver,
                f"Unknown version 2099-01-01 returned error.code={err.get('code')!r} (expected -32022).",
            )

    for tool_name, resp in null_noarg_results or []:
        ok_null = not _is_denied_response(resp)
        add_check(
            "C01_NULL_NOARG",
            ok_null,
            f"{tool_name}(arguments=null) accepted={ok_null}.",
        )

    for hidden_name, resp in hidden_tool_results or []:
        denied = _is_denied_response(resp)
        add_check(
            "C42_HIDDEN_TOOL_GATE",
            denied,
            f"Hidden tool '{hidden_name}' denied={denied}.",
        )

    for tool_name, arg_name, resp in flag_smuggle_results or []:
        denied = _is_denied_response(resp)
        add_check(
            "C42_CLI_FLAG_SMUGGLE",
            denied,
            f"{tool_name}({arg_name}='--audit-tui') rejected={denied}.",
        )

    failed_errors = [c for c in checks if not c["ok"] and c["severity"] == "error"]
    return {
        "passed": len(failed_errors) == 0,
        "checks": checks,
        "lint": lint_report,
    }


def probe_server(
    cmd: List[str],
    *,
    protocol_version: str,
    probe_null_noarg: bool = False,
    hidden_tools: Optional[List[str]] = None,
    flag_smuggle_specs: Optional[List[Tuple[str, str]]] = None,
    codex_budget_bytes: int = 5000,
    catalog_budget_bytes: int = 65536,
    allow_open_objects: bool = False,
    timeout_s: float = 10.0,
) -> Dict[str, Any]:
    with StdioRpcClient(cmd, timeout_s=timeout_s) as client:
        discover_res: Optional[Dict[str, Any]] = None
        bad_version_res: Optional[Dict[str, Any]] = None

        if protocol_version == "2026-07-28":
            meta_2026 = {
                "_meta": {
                    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                    "io.modelcontextprotocol/clientCapabilities": {},
                }
            }
            discover_res = client.call("server/discover", meta_2026)
            list_res_1 = client.call("tools/list", meta_2026)
            list_res_2 = client.call("tools/list", meta_2026)
            bad_version_res = client.call(
                "tools/list",
                {
                    "_meta": {
                        "io.modelcontextprotocol/protocolVersion": "2099-01-01",
                        "io.modelcontextprotocol/clientCapabilities": {},
                    }
                },
            )
            call_meta = meta_2026
        else:
            client.call(
                "initialize",
                {
                    "protocolVersion": protocol_version,
                    "capabilities": {},
                    "clientInfo": {"name": "tool-schema-design-probe", "version": "1.0"},
                },
            )
            list_res_1 = client.call("tools/list", {})
            list_res_2 = client.call("tools/list", {})
            call_meta = {}

        null_noarg_results: List[Tuple[str, Dict[str, Any]]] = []
        if probe_null_noarg:
            tools = list_res_1.get("result", {}).get("tools") or []
            for tool in tools:
                if isinstance(tool, dict) and _is_readonly_noarg_tool(tool):
                    name = tool["name"]
                    params: Dict[str, Any] = {"name": name, "arguments": None}
                    params.update(call_meta)
                    null_noarg_results.append((name, client.call("tools/call", params)))

        hidden_tool_results: List[Tuple[str, Dict[str, Any]]] = []
        for hidden_name in hidden_tools or []:
            params = {"name": hidden_name, "arguments": {}}
            params.update(call_meta)
            hidden_tool_results.append((hidden_name, client.call("tools/call", params)))

        flag_smuggle_results: List[Tuple[str, str, Dict[str, Any]]] = []
        for tool_name, arg_name in flag_smuggle_specs or []:
            params = {"name": tool_name, "arguments": {arg_name: "--audit-tui"}}
            params.update(call_meta)
            flag_smuggle_results.append((tool_name, arg_name, client.call("tools/call", params)))

    return evaluate_probe_session(
        list_res_1=list_res_1,
        list_res_2=list_res_2,
        discover_res=discover_res,
        bad_version_res=bad_version_res,
        null_noarg_results=null_noarg_results,
        hidden_tool_results=hidden_tool_results,
        flag_smuggle_results=flag_smuggle_results,
        protocol_version=protocol_version,
        codex_budget_bytes=codex_budget_bytes,
        catalog_budget_bytes=catalog_budget_bytes,
        allow_open_objects=allow_open_objects,
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Active stdio MCP server probe for C01/C34/C35/C41/C42 verification."
    )
    parser.add_argument(
        "--protocol-version",
        default="2025-11-25",
        choices=["2025-11-25", "2026-07-28"],
        help="MCP protocol era to probe (default: 2025-11-25).",
    )
    parser.add_argument(
        "--probe-null-noarg",
        action="store_true",
        help="Invoke readOnlyHint zero-arg tools with arguments: null (C01).",
    )
    parser.add_argument(
        "--probe-hidden-tool",
        action="append",
        default=[],
        help="Tool name expected to be hidden/denied on tools/call (C42; repeatable).",
    )
    parser.add_argument(
        "--probe-flag-smuggle",
        action="append",
        default=[],
        help="CLI-wrapping '<tool>:<arg>' pair to probe with '--audit-tui' (C42; repeatable).",
    )
    parser.add_argument("--codex-budget", type=int, default=5000)
    parser.add_argument("--catalog-budget", type=int, default=65536)
    parser.add_argument("--allow-open-objects", action="store_true")
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument("--json", dest="as_json", action="store_true")
    parser.add_argument("server_cmd", nargs=argparse.REMAINDER, help="MCP server command after '--'.")
    args = parser.parse_args(argv)

    cmd = list(args.server_cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        parser.error("Provide the target MCP server command after '--'.")

    smuggle_specs: List[Tuple[str, str]] = []
    for raw in args.probe_flag_smuggle:
        if ":" not in raw:
            parser.error(f"--probe-flag-smuggle must use '<tool>:<arg>' format, got {raw!r}")
        t, a = raw.split(":", 1)
        smuggle_specs.append((t, a))

    report = probe_server(
        cmd,
        protocol_version=args.protocol_version,
        probe_null_noarg=args.probe_null_noarg,
        hidden_tools=args.probe_hidden_tool,
        flag_smuggle_specs=smuggle_specs,
        codex_budget_bytes=args.codex_budget,
        catalog_budget_bytes=args.catalog_budget,
        allow_open_objects=args.allow_open_objects,
        timeout_s=args.timeout,
    )

    if args.as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        status = "PASS" if report["passed"] else "FAIL"
        print(f"[{status}] Active MCP Probe ({args.protocol_version})")
        for chk in report["checks"]:
            mark = "OK" if chk["ok"] else "FAIL"
            print(f"  [{mark}] {chk['code']}: {chk['detail']}")
        for f in report["lint"].get("findings", []):
            if f["severity"] in ("error", "warning"):
                print(f"  [LINT {f['severity'].upper()}] {f['tool']} {f['path']} ({f['code']}): {f['message']}")

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
