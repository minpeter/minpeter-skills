#!/usr/bin/env python3
"""Unit tests for mcp_telemetry_proxy.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

_SCRIPT = Path(__file__).with_name("mcp_telemetry_proxy.py")
_SPEC = importlib.util.spec_from_file_location("mcp_telemetry_proxy", _SCRIPT)
assert _SPEC and _SPEC.loader
proxy_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(proxy_mod)


class TestMcpTelemetryProxy(unittest.TestCase):
    def test_tracks_initialize_discover_list_and_calls(self):
        tracker = proxy_mod.TelemetryTracker(
            harness="harness-a",
            scenario="S1",
            variant="candidate",
            codex_budget_bytes=120,
        )

        init_req = tracker.on_client_message(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            now_ms=10.0,
        )
        self.assertEqual(init_req[0]["event"], "initialize_req")
        self.assertEqual(init_req[0]["protocolVersion"], "2025-11-25")

        init_res = tracker.on_server_message(
            {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-11-25", "instructions": "Use health first."}},
            now_ms=25.0,
        )
        self.assertEqual(init_res[0]["event"], "initialize_res")
        self.assertEqual(init_res[0]["instructionsBytes"], len("Use health first."))
        self.assertEqual(init_res[0]["latencyMs"], 15)

        tracker.on_client_message({"jsonrpc": "2.0", "id": 2, "method": "server/discover", "params": {}}, now_ms=30.0)
        disc_res = tracker.on_server_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "result": {
                    "resultType": "complete",
                    "cacheScope": "public",
                    "supportedVersions": ["2026-07-28", "2025-11-25"],
                },
            },
            now_ms=36.0,
        )
        self.assertEqual(disc_res[0]["event"], "server_discover_res")
        self.assertEqual(disc_res[0]["resultType"], "complete")
        self.assertEqual(disc_res[0]["supportedVersions"], ["2026-07-28", "2025-11-25"])

        big_schema = {
            "type": "object",
            "properties": {f"field_{i}": {"type": "string", "description": "x" * 20} for i in range(6)},
            "additionalProperties": False,
        }
        tracker.on_client_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}}, now_ms=40.0)
        list_res = tracker.on_server_message(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "result": {
                    "resultType": "complete",
                    "ttlMs": 300000,
                    "cacheScope": "private",
                    "tools": [
                        {"name": "small_tool", "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
                        {"name": "big_tool", "inputSchema": big_schema},
                    ],
                },
            },
            now_ms=45.0,
        )
        ev = list_res[0]
        self.assertEqual(ev["event"], "tools_list")
        self.assertEqual(ev["toolCount"], 2)
        self.assertEqual(ev["over5kCount"], 1)
        self.assertEqual(ev["resultType"], "complete")
        self.assertEqual(ev["ttlMs"], 300000)
        self.assertEqual(ev["cacheScope"], "private")
        self.assertEqual(len(ev["catalogHash"]), 16)

    def test_classifies_ok_tool_error_and_rpc_error(self):
        tracker = proxy_mod.TelemetryTracker()

        # 1. Successful tool call
        tracker.on_client_message(
            {"jsonrpc": "2.0", "id": "c1", "method": "tools/call", "params": {"name": "list_items", "arguments": {}}},
            now_ms=100.0,
        )
        ok_ev = tracker.on_server_message(
            {"jsonrpc": "2.0", "id": "c1", "result": {"content": [{"type": "text", "text": "ok"}]}},
            now_ms=112.0,
        )[0]
        self.assertEqual(ok_ev["status"], "ok")
        self.assertEqual(ok_ev["seq"], 1)
        self.assertIsNone(ok_ev["errorCode"])

        # 2. Structured execution error (isError: true)
        tracker.on_client_message(
            {"jsonrpc": "2.0", "id": "c2", "method": "tools/call", "params": {"name": "get_item", "arguments": {"id": "bad"}}},
            now_ms=120.0,
        )
        err_ev = tracker.on_server_message(
            {
                "jsonrpc": "2.0",
                "id": "c2",
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": '{"error":{"code":"NOT_FOUND","message":"Unknown id"}}'}],
                },
            },
            now_ms=126.0,
        )[0]
        self.assertEqual(err_ev["status"], "tool_error")
        self.assertEqual(err_ev["seq"], 2)
        self.assertEqual(err_ev["errorCode"], "NOT_FOUND")
        self.assertEqual(err_ev["errorMessage"], "Unknown id")

        # 3. Protocol JSON-RPC error
        tracker.on_client_message(
            {"jsonrpc": "2.0", "id": "c3", "method": "tools/call", "params": {"name": "hidden_tool", "arguments": {}}},
            now_ms=130.0,
        )
        rpc_ev = tracker.on_server_message(
            {"jsonrpc": "2.0", "id": "c3", "error": {"code": -32602, "message": "Unknown tool"}},
            now_ms=133.0,
        )[0]
        self.assertEqual(rpc_ev["status"], "rpc_error")
        self.assertEqual(rpc_ev["seq"], 3)
        self.assertEqual(rpc_ev["errorCode"], "-32602")
        self.assertEqual(rpc_ev["errorMessage"], "Unknown tool")


if __name__ == "__main__":
    unittest.main()
