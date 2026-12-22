#!/usr/bin/env python3
"""Unit tests for probe_mcp_server.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

_SCRIPT = Path(__file__).with_name("probe_mcp_server.py")
_SPEC = importlib.util.spec_from_file_location("probe_mcp_server", _SCRIPT)
assert _SPEC and _SPEC.loader
probe_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(probe_mod)


def _sample_tool(name: str = "list_items") -> dict:
    return {
        "annotations": {"readOnlyHint": True},
        "description": "List items. Do not use for mutations; use update_item instead.",
        "inputSchema": {
            "additionalProperties": False,
            "properties": {},
            "type": "object",
        },
        "name": name,
    }


class TestProbeMcpServer(unittest.TestCase):
    def test_2026_compliant_session_passes_all_checks(self):
        list_res = {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "cacheScope": "private",
                "resultType": "complete",
                "tools": [_sample_tool()],
                "ttlMs": 300000,
            },
        }
        discover_res = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "cacheScope": "public",
                "resultType": "complete",
                "supportedVersions": ["2026-07-28", "2025-11-25"],
            },
        }
        bad_ver_res = {
            "jsonrpc": "2.0",
            "id": 4,
            "error": {"code": -32022, "message": "Unsupported protocol version"},
        }
        report = probe_mod.evaluate_probe_session(
            list_res_1=list_res,
            list_res_2=list_res,
            discover_res=discover_res,
            bad_version_res=bad_ver_res,
            null_noarg_results=[("list_items", {"result": {"content": [{"type": "text", "text": "ok"}]}})],
            hidden_tool_results=[("secret_admin", {"result": {"isError": True, "content": [{"type": "text", "text": "denied"}]}})],
            flag_smuggle_results=[("check_code", "target", {"result": {"isError": True, "content": [{"type": "text", "text": "blocked"}]}})],
            protocol_version="2026-07-28",
        )
        self.assertTrue(report["passed"])
        codes = {c["code"]: c["ok"] for c in report["checks"]}
        self.assertTrue(codes["C35_CANONICAL_STABILITY"])
        self.assertTrue(codes["C41_SERVER_DISCOVER"])
        self.assertTrue(codes["C41_UNKNOWN_VERSION_GATE"])
        self.assertTrue(codes["C01_NULL_NOARG"])
        self.assertTrue(codes["C42_HIDDEN_TOOL_GATE"])
        self.assertTrue(codes["C42_CLI_FLAG_SMUGGLE"])

    def test_catches_non_deterministic_list_and_unblocked_security_probes(self):
        t1 = _sample_tool("alpha")
        t2 = _sample_tool("beta")
        res_a = {"result": {"tools": [t1, t2]}}
        res_b = {"result": {"tools": [t2, t1]}}
        report = probe_mod.evaluate_probe_session(
            list_res_1=res_a,
            list_res_2=res_b,
            hidden_tool_results=[("hidden_tool", {"result": {"content": [{"type": "text", "text": "oops executed"}]}})],
            flag_smuggle_results=[("run_cli", "target", {"result": {"content": [{"type": "text", "text": "oops ran flag"}]}})],
            protocol_version="2025-11-25",
        )
        self.assertFalse(report["passed"])
        codes = {c["code"]: c["ok"] for c in report["checks"]}
        self.assertFalse(codes["C35_CANONICAL_STABILITY"])
        self.assertFalse(codes["C42_HIDDEN_TOOL_GATE"])
        self.assertFalse(codes["C42_CLI_FLAG_SMUGGLE"])


if __name__ == "__main__":
    unittest.main()
