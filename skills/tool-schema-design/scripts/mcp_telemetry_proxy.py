#!/usr/bin/env python3
"""Transparent, zero-dependency stdio JSON-RPC telemetry proxy for live MCP evals.

Place between any MCP host/harness (Claude Code, OpenCode, Pi, Codex, etc.) and
a stdio MCP server to record protocol negotiation, wire schema budgets (C34/C35),
tool call traces, error recovery, and per-call latency without modifying either side.

Usage:
  python3 mcp_telemetry_proxy.py --log trace.jsonl -- <server-cmd> [args...]

Environment fallbacks:
  MCP_TELEMETRY_LOG   Output JSONL file path (used when --log is omitted)
  MCP_HARNESS         Optional harness label recorded on each event
  MCP_SCENARIO        Optional scenario ID recorded on each event
  MCP_VARIANT         Optional variant label (e.g. before, candidate, postfix)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CODEX_COMPACTION_THRESHOLD_BYTES = 5000


def _canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _extract_error_info(result: Any) -> Tuple[str, Optional[str], Optional[str]]:
    """Classify a JSON-RPC tools/call result into (status, error_code, error_message)."""
    if not isinstance(result, dict):
        return "ok", None, None
    if result.get("isError") is not True:
        return "ok", None, None

    err_code: Optional[str] = None
    err_msg: Optional[str] = None

    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        err_obj = structured.get("error") if isinstance(structured.get("error"), dict) else structured
        if isinstance(err_obj.get("code"), str):
            err_code = err_obj["code"]
        if isinstance(err_obj.get("message"), str):
            err_msg = err_obj["message"]

    content = result.get("content")
    if isinstance(content, list):
        texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        joined = " ".join(t for t in texts if isinstance(t, str)).strip()
        if joined:
            if err_code is None:
                try:
                    parsed = json.loads(joined)
                    if isinstance(parsed, dict):
                        inner = parsed.get("error") if isinstance(parsed.get("error"), dict) else parsed
                        if isinstance(inner.get("code"), str):
                            err_code = inner["code"]
                        if isinstance(inner.get("message"), str) and err_msg is None:
                            err_msg = inner["message"]
                except json.JSONDecodeError:
                    pass
            if err_msg is None:
                err_msg = joined

    if err_msg is not None and len(err_msg) > 240:
        err_msg = err_msg[:240]
    return "tool_error", err_code, err_msg


class TelemetryTracker:
    """Tracks in-flight JSON-RPC requests and emits structured JSONL events."""

    def __init__(
        self,
        *,
        harness: str = "",
        scenario: str = "",
        variant: str = "",
        codex_budget_bytes: int = CODEX_COMPACTION_THRESHOLD_BYTES,
    ) -> None:
        self.meta: Dict[str, str] = {}
        if harness:
            self.meta["harness"] = harness
        if scenario:
            self.meta["scenario"] = scenario
        if variant:
            self.meta["variant"] = variant
        self.codex_budget_bytes = codex_budget_bytes
        self._pending: Dict[str, Dict[str, Any]] = {}
        self._call_seq = 0

    def _event(self, event_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {"ts": time.time(), "event": event_name}
        out.update(self.meta)
        out.update(payload)
        return out

    def on_client_message(self, msg: Any, *, now_ms: Optional[float] = None) -> List[Dict[str, Any]]:
        if not isinstance(msg, dict):
            return []
        method = msg.get("method")
        req_id = msg.get("id")
        if not isinstance(method, str) or req_id is None:
            return []

        t_ms = time.monotonic() * 1000.0 if now_ms is None else now_ms
        key = json.dumps(req_id, sort_keys=True)
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        entry: Dict[str, Any] = {"method": method, "start_ms": t_ms, "params": params}

        events: List[Dict[str, Any]] = []
        if method == "tools/call":
            self._call_seq += 1
            entry["seq"] = self._call_seq
        elif method == "initialize":
            events.append(
                self._event(
                    "initialize_req",
                    {"protocolVersion": params.get("protocolVersion")},
                )
            )
        elif method == "server/discover":
            events.append(self._event("server_discover_req", {}))

        self._pending[key] = entry
        return events

    def on_server_message(self, msg: Any, *, now_ms: Optional[float] = None) -> List[Dict[str, Any]]:
        if not isinstance(msg, dict):
            return []
        req_id = msg.get("id")
        if req_id is None:
            return []

        key = json.dumps(req_id, sort_keys=True)
        pending = self._pending.pop(key, None)
        if pending is None:
            return []

        t_ms = time.monotonic() * 1000.0 if now_ms is None else now_ms
        latency_ms = max(0, int(round(t_ms - pending["start_ms"])))
        method = pending["method"]
        result = msg.get("result")
        error = msg.get("error")

        if method == "initialize":
            instructions = result.get("instructions", "") if isinstance(result, dict) else ""
            return [
                self._event(
                    "initialize_res",
                    {
                        "protocolVersion": result.get("protocolVersion") if isinstance(result, dict) else None,
                        "instructionsBytes": len(instructions.encode("utf-8")) if isinstance(instructions, str) else 0,
                        "latencyMs": latency_ms,
                        "hasError": error is not None,
                    },
                )
            ]

        if method == "server/discover":
            supported = result.get("supportedVersions") if isinstance(result, dict) else None
            return [
                self._event(
                    "server_discover_res",
                    {
                        "resultType": result.get("resultType") if isinstance(result, dict) else None,
                        "cacheScope": result.get("cacheScope") if isinstance(result, dict) else None,
                        "supportedVersions": supported if isinstance(supported, list) else None,
                        "latencyMs": latency_ms,
                        "hasError": error is not None,
                    },
                )
            ]

        if method == "tools/list":
            tools = result.get("tools", []) if isinstance(result, dict) else []
            if not isinstance(tools, list):
                tools = []
            schema_sizes: List[int] = []
            for tool in tools:
                if isinstance(tool, dict) and isinstance(tool.get("inputSchema"), dict):
                    schema_sizes.append(len(_canonical_json_bytes(tool["inputSchema"])))
            total_bytes = len(_canonical_json_bytes(tools))
            catalog_hash = hashlib.sha256(_canonical_json_bytes(tools)).hexdigest()[:16]
            return [
                self._event(
                    "tools_list",
                    {
                        "toolCount": len(tools),
                        "totalToolsBytes": total_bytes,
                        "maxInputSchemaBytes": max(schema_sizes) if schema_sizes else 0,
                        "over5kCount": sum(1 for sz in schema_sizes if sz > self.codex_budget_bytes),
                        "catalogHash": catalog_hash,
                        "resultType": result.get("resultType") if isinstance(result, dict) else None,
                        "ttlMs": result.get("ttlMs") if isinstance(result, dict) else None,
                        "cacheScope": result.get("cacheScope") if isinstance(result, dict) else None,
                        "latencyMs": latency_ms,
                        "hasError": error is not None,
                    },
                )
            ]

        if method == "tools/call":
            params = pending["params"]
            tool_name = params.get("name", "")
            args = params.get("arguments")
            if isinstance(error, dict):
                status = "rpc_error"
                err_code: Optional[str] = str(error.get("code")) if error.get("code") is not None else None
                err_msg_raw = error.get("message")
                err_msg = str(err_msg_raw)[:240] if err_msg_raw is not None else None
            else:
                status, err_code, err_msg = _extract_error_info(result)
            return [
                self._event(
                    "tool_call",
                    {
                        "seq": pending.get("seq", 0),
                        "tool": tool_name,
                        "args": args,
                        "status": status,
                        "errorCode": err_code,
                        "errorMessage": err_msg,
                        "latencyMs": latency_ms,
                    },
                )
            ]

        return []


def run_proxy(server_cmd: List[str], *, log_path: Optional[Path], tracker: TelemetryTracker) -> int:
    log_lock = threading.Lock()
    log_fh = None
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_fh = log_path.open("a", encoding="utf-8")

    def emit(events: List[Dict[str, Any]]) -> None:
        if log_fh is None or not events:
            return
        with log_lock:
            for ev in events:
                log_fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
            log_fh.flush()

    proc = subprocess.Popen(
        server_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=sys.stderr,
        bufsize=0,
    )
    assert proc.stdin is not None and proc.stdout is not None

    def pump_client_to_server() -> None:
        try:
            for raw_line in sys.stdin.buffer:
                try:
                    msg = json.loads(raw_line.decode("utf-8"))
                    emit(tracker.on_client_message(msg))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass
                proc.stdin.write(raw_line)
                proc.stdin.flush()
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def pump_server_to_client() -> None:
        try:
            for raw_line in proc.stdout:
                try:
                    msg = json.loads(raw_line.decode("utf-8"))
                    emit(tracker.on_server_message(msg))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    pass
                sys.stdout.buffer.write(raw_line)
                sys.stdout.buffer.flush()
        except BrokenPipeError:
            pass

    t_in = threading.Thread(target=pump_client_to_server, daemon=True)
    t_out = threading.Thread(target=pump_server_to_client, daemon=True)
    t_in.start()
    t_out.start()

    code = proc.wait()
    t_out.join(timeout=2.0)
    if log_fh is not None:
        log_fh.close()
    return code


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Transparent stdio JSON-RPC telemetry proxy for live MCP evaluations."
    )
    parser.add_argument("--log", default=os.environ.get("MCP_TELEMETRY_LOG"), help="Output JSONL log path.")
    parser.add_argument("--harness", default=os.environ.get("MCP_HARNESS", ""), help="Harness label.")
    parser.add_argument("--scenario", default=os.environ.get("MCP_SCENARIO", ""), help="Scenario ID.")
    parser.add_argument("--variant", default=os.environ.get("MCP_VARIANT", ""), help="Variant label.")
    parser.add_argument(
        "--codex-budget",
        type=int,
        default=CODEX_COMPACTION_THRESHOLD_BYTES,
        help="Per-tool inputSchema compaction threshold in bytes (default 5000).",
    )
    parser.add_argument("server_cmd", nargs=argparse.REMAINDER, help="MCP server command after '--'.")
    args = parser.parse_args(argv)

    cmd = list(args.server_cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        parser.error("Provide the target MCP server command after '--'.")

    tracker = TelemetryTracker(
        harness=args.harness,
        scenario=args.scenario,
        variant=args.variant,
        codex_budget_bytes=args.codex_budget,
    )
    log_path = Path(args.log) if args.log else None
    return run_proxy(cmd, log_path=log_path, tracker=tracker)


if __name__ == "__main__":
    raise SystemExit(main())
