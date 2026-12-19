"""Zero-dependency unit tests for selfaudit-mcp stdio JSON-RPC 2.0 server."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / "server.py"

SAMPLE_CSV = "\n".join([
    "Date,Description,Amount",
    "2026-09-01,SPOTIFY USA 888444,-10.99",
    "2026-10-01,SPOTIFY USA 888444,-11.99",
    "2026-11-01,SPOTIFY USA 888444,-11.99",
    "2026-09-15,NETFLIX.COM,-15.49",
    "2026-10-15,NETFLIX.COM,-17.99",
    "2026-11-15,NETFLIX.COM,-17.99",
    "2026-10-01,PAYROLL DEPOSIT,4200.00",
    "2026-10-12,WHOLE FOODS MARKET,-94.30",
])


class SelfAuditMCPTest(unittest.TestCase):
    def _run_rpc(self, requests: list[dict]) -> list[dict]:
        payload = "\n".join(json.dumps(r) for r in requests) + "\n"
        proc = subprocess.run(
            [sys.executable, str(SERVER)],
            input=payload,
            text=True,
            capture_output=True,
            check=True,
        )
        return [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]

    def test_initialize_and_tools_list(self) -> None:
        res = self._run_rpc([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ])
        self.assertEqual(res[0]["result"]["serverInfo"]["name"], "selfaudit-mcp")
        tool_names = [t["name"] for t in res[1]["result"]["tools"]]
        self.assertEqual(tool_names, ["detect_subscriptions", "summarize_cashflow"])

    def test_detect_subscriptions_and_price_hikes(self) -> None:
        res = self._run_rpc([
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "detect_subscriptions", "arguments": {"csv_text": SAMPLE_CSV}},
            }
        ])
        self.assertFalse(res[0]["result"]["isError"])
        data = json.loads(res[0]["result"]["content"][0]["text"])
        self.assertEqual(data["subscriptions_found"], 2)
        self.assertEqual(len(data["price_hikes_detected"]), 2)
        self.assertAlmostEqual(data["estimated_total_annual_subscriptions"], 359.76, places=2)

    def test_summarize_cashflow(self) -> None:
        res = self._run_rpc([
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "summarize_cashflow", "arguments": {"csv_text": SAMPLE_CSV}},
            }
        ])
        self.assertFalse(res[0]["result"]["isError"])
        data = json.loads(res[0]["result"]["content"][0]["text"])
        self.assertEqual(data["transactions_parsed"], 8)
        self.assertGreaterEqual(len(data["months"]), 3)


if __name__ == "__main__":
    unittest.main()
