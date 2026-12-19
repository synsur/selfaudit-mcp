#!/usr/bin/env python3
"""SelfAudit Local MCP Server (100% Offline, Zero-Upload, Zero-Plaid).

Spec-compliant Model Context Protocol (MCP) stdio JSON-RPC 2.0 server using Python 3 stdlib only.
Analyzes local exported bank/card CSV statements completely offline on the user's machine — zero
network calls, zero bank credentials, zero Plaid, zero data leaving disk.

Companion web suite (13 free offline browser tools): https://selfaudit.org

Run:
    python3 tools/selfaudit_mcp/server.py
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

SERVER_INFO = {
    "name": "selfaudit-mcp",
    "title": "SelfAudit Local Finance MCP",
    "version": "0.2.0",
    "websiteUrl": "https://selfaudit.org",
}
PROTOCOL_VERSION = "2024-11-05"
CANONICAL_URL = "https://selfaudit.org"

DATE_FORMATS = (
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%b %d, %Y",
    "%d-%b-%Y",
)

DATE_COL_HINTS = ("date", "posted", "transaction date", "trans date", "posting date")
DESC_COL_HINTS = ("description", "merchant", "name", "payee", "memo", "details", "narrative")
AMT_COL_HINTS = ("amount", "amt", "value", "total", "usd")
DEBIT_COL_HINTS = ("debit", "withdrawal", "charge", "outflow")
CREDIT_COL_HINTS = ("credit", "deposit", "payment", "inflow")


def _parse_date(raw: str) -> datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _parse_amount(raw: str) -> float | None:
    s = str(raw or "").strip()
    if not s:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1]
    s = re.sub(r"[^0-9.\-]", "", s)
    if not s or s in ("-", ".", "-."):
        return None
    try:
        v = float(s)
        if not math.isfinite(v):
            return None
        return -abs(v) if neg else v
    except ValueError:
        return None


def normalize_merchant(desc: str) -> str:
    """Normalize raw bank statement descriptors into a clean recurring-merchant key."""
    s = str(desc or "").upper()
    s = re.sub(r"\b(POS|ACH|DEBIT|CARD|PURCHASE|RECURRING|AUTOPAY|PAYMENT|SQ \*|TST\*|PAYPAL \*|SP )\b", " ", s)
    s = re.sub(r"#\d+|\*+\w+|\b\d{3,}\b|\b\d{2}/\d{2}\b", " ", s)
    s = re.sub(r"[^A-Z0-9\s&]", " ", s)
    tokens = [t for t in s.split() if len(t) > 1][:4]
    return " ".join(tokens) or "UNKNOWN"


def _find_col(headers: list[str], hints: tuple[str, ...]) -> int | None:
    low = [h.strip().lower() for h in headers]
    for hint in hints:
        for idx, name in enumerate(low):
            if name == hint:
                return idx
    for hint in hints:
        for idx, name in enumerate(low):
            if hint in name:
                return idx
    return None


def parse_csv_transactions(csv_text: str) -> list[dict[str, Any]]:
    """Parse common US/CA/UK bank & credit card CSV exports into normalized transactions."""
    reader = csv.reader(io.StringIO(csv_text.lstrip("\ufeff")))
    rows = [r for r in reader if any(c.strip() for c in r)]
    if len(rows) < 2:
        return []

    headers = rows[0]
    date_i = _find_col(headers, DATE_COL_HINTS)
    desc_i = _find_col(headers, DESC_COL_HINTS)
    amt_i = _find_col(headers, AMT_COL_HINTS)
    debit_i = _find_col(headers, DEBIT_COL_HINTS)
    credit_i = _find_col(headers, CREDIT_COL_HINTS)

    if date_i is None or desc_i is None or (amt_i is None and debit_i is None):
        raise ValueError(
            f"Could not detect required CSV columns (date, description, amount/debit). Found headers: {headers}"
        )

    txns: list[dict[str, Any]] = []
    for row in rows[1:]:
        if len(row) <= max(i for i in (date_i, desc_i, amt_i, debit_i, credit_i) if i is not None):
            continue
        dt = _parse_date(row[date_i])
        if dt is None:
            continue
        desc = row[desc_i].strip()
        if not desc:
            continue

        amount: float | None = None
        if amt_i is not None:
            amount = _parse_amount(row[amt_i])
        else:
            d_val = _parse_amount(row[debit_i]) if debit_i is not None else None
            c_val = _parse_amount(row[credit_i]) if credit_i is not None else None
            if d_val:
                amount = -abs(d_val)
            elif c_val:
                amount = abs(c_val)
        if amount is None or amount == 0.0:
            continue

        txns.append({
            "date": dt.strftime("%Y-%m-%d"),
            "dt": dt,
            "description": desc,
            "merchant": normalize_merchant(desc),
            "amount": round(amount, 2),
        })
    return sorted(txns, key=lambda t: t["date"])


def _load_csv_input(args: dict[str, Any]) -> list[dict[str, Any]]:
    csv_text = str(args.get("csv_text") or "").strip()
    file_path = str(args.get("csv_path") or "").strip()
    if file_path:
        p = Path(file_path).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"CSV file not found: {p}")
        if p.stat().st_size > 25 * 1024 * 1024:
            raise ValueError("CSV file exceeds 25 MB safety limit")
        csv_text = p.read_text(encoding="utf-8", errors="replace")
    if not csv_text:
        raise ValueError("Provide either `csv_path` (local file path) or `csv_text`.")
    return parse_csv_transactions(csv_text)


def detect_subscriptions(args: dict[str, Any]) -> dict[str, Any]:
    """Detect recurring subscriptions & sneaky price hikes locally from bank CSV data."""
    txns = _load_csv_input(args)
    # Handle statements where expenses are positive (some credit card CSVs) vs negative (checking).
    neg_count = sum(1 for t in txns if t["amount"] < 0)
    pos_count = sum(1 for t in txns if t["amount"] > 0)
    expenses_are_positive = bool(args.get("expenses_are_positive")) or (neg_count == 0 and pos_count > 0)

    by_merchant: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in txns:
        is_spend = (t["amount"] > 0) if expenses_are_positive else (t["amount"] < 0)
        if not is_spend:
            continue
        by_merchant[t["merchant"]].append({**t, "spend": round(abs(t["amount"]), 2)})

    subs: list[dict[str, Any]] = []
    price_hikes: list[dict[str, Any]] = []
    for merchant, items in by_merchant.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda x: x["dt"])
        gaps = [(items[i]["dt"] - items[i - 1]["dt"]).days for i in range(1, len(items))]
        valid_gaps = [g for g in gaps if g >= 5]
        if not valid_gaps:
            continue
        med_gap = statistics.median(valid_gaps)
        cadence = None
        annual_mult = 0.0
        if 24 <= med_gap <= 36:
            cadence, annual_mult = "monthly", 12.0
        elif 6 <= med_gap <= 8:
            cadence, annual_mult = "weekly", 52.0
        elif 12 <= med_gap <= 16:
            cadence, annual_mult = "biweekly", 26.0
        elif 80 <= med_gap <= 100:
            cadence, annual_mult = "quarterly", 4.0
        elif 350 <= med_gap <= 380:
            cadence, annual_mult = "annual", 1.0
        if not cadence:
            continue

        spends = [x["spend"] for x in items]
        first_amt, latest_amt = spends[0], spends[-1]
        med_amt = statistics.median(spends)
        spread = (max(spends) - min(spends)) / max(0.01, med_amt)
        if spread > 0.65:
            continue  # Too variable to be a fixed subscription

        entry = {
            "merchant": merchant,
            "cadence": cadence,
            "occurrences": len(items),
            "first_charge_date": items[0]["date"],
            "last_charge_date": items[-1]["date"],
            "latest_amount": latest_amt,
            "estimated_annual_cost": round(latest_amt * annual_mult, 2),
        }
        subs.append(entry)
        if latest_amt > first_amt * 1.02:
            delta = round(latest_amt - first_amt, 2)
            pct = round(((latest_amt - first_amt) / first_amt) * 100.0, 1)
            price_hikes.append({
                "merchant": merchant,
                "old_amount": first_amt,
                "new_amount": latest_amt,
                "increase_per_cycle": delta,
                "increase_pct": pct,
                "annualized_extra_cost": round(delta * annual_mult, 2),
            })

    subs.sort(key=lambda s: s["estimated_annual_cost"], reverse=True)
    price_hikes.sort(key=lambda h: h["annualized_extra_cost"], reverse=True)
    return {
        "privacy": "100% local execution — zero bytes uploaded, zero Plaid credentials used.",
        "transactions_parsed": len(txns),
        "subscriptions_found": len(subs),
        "estimated_total_annual_subscriptions": round(sum(s["estimated_annual_cost"] for s in subs), 2),
        "subscriptions": subs,
        "price_hikes_detected": price_hikes,
        "interactive_visual_suite": f"{CANONICAL_URL}/tools/subscription-hunter/",
    }


def summarize_cashflow(args: dict[str, Any]) -> dict[str, Any]:
    """Produce a monthly inflow/outflow and top-merchant breakdown locally from bank CSV data."""
    txns = _load_csv_input(args)
    by_month: dict[str, dict[str, float]] = defaultdict(lambda: {"inflow": 0.0, "outflow": 0.0})
    merchant_spend: dict[str, float] = defaultdict(float)

    for t in txns:
        ym = t["date"][:7]
        amt = t["amount"]
        if amt > 0:
            by_month[ym]["inflow"] += amt
        else:
            out_v = abs(amt)
            by_month[ym]["outflow"] += out_v
            merchant_spend[t["merchant"]] += out_v

    monthly = []
    for ym in sorted(by_month):
        inf = round(by_month[ym]["inflow"], 2)
        outf = round(by_month[ym]["outflow"], 2)
        monthly.append({"month": ym, "inflow": inf, "outflow": outf, "net": round(inf - outf, 2)})

    top_merchants = [
        {"merchant": m, "total_spend": round(v, 2)}
        for m, v in sorted(merchant_spend.items(), key=lambda kv: kv[1], reverse=True)[:15]
    ]
    return {
        "privacy": "100% local execution — zero cloud sync.",
        "transactions_parsed": len(txns),
        "months": monthly,
        "top_merchants": top_merchants,
        "interactive_sankey_and_wrapped": f"{CANONICAL_URL}/",
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "detect_subscriptions",
        "title": "Detect Subscriptions & Price Hikes",
        "description": (
            "100% offline, zero-Plaid subscription & price-hike detector. Parses a local bank or credit-card "
            "CSV statement (via `csv_path` or `csv_text`) to find recurring weekly/monthly/annual charges, "
            "estimate annualized spend, and flag sneaky subscription price increases without uploading data."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "csv_path": {"type": "string", "description": "Absolute local path to an exported bank/card CSV file."},
                "csv_text": {"type": "string", "description": "Raw CSV text (alternative to csv_path)."},
                "expenses_are_positive": {
                    "type": "boolean",
                    "description": "Set true if card statement lists expenses as positive numbers.",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Detect Subscriptions & Price Hikes",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "summarize_cashflow",
        "title": "Summarize Monthly Cashflow",
        "description": (
            "100% offline monthly cashflow and top-merchant analyzer. Computes inflow, outflow, net savings, "
            "and top 15 spend merchants locally from an exported bank CSV without Plaid or cloud servers."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "csv_path": {"type": "string", "description": "Absolute local path to an exported bank/card CSV file."},
                "csv_text": {"type": "string", "description": "Raw CSV text (alternative to csv_path)."},
            },
            "additionalProperties": False,
        },
        "annotations": {
            "title": "Summarize Monthly Cashflow",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
]


def handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "detect_subscriptions":
                data = detect_subscriptions(args)
            elif name == "summarize_cashflow":
                data = summarize_cashflow(args)
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }
    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
