# selfaudit-mcp

**100% offline, zero-Plaid personal finance MCP server & Claude Skill** powered by **[SelfAudit](https://selfaudit.org)**.

Audit exported bank and credit-card CSV statements for forgotten subscriptions, sneaky subscription price hikes, and monthly cashflow leaks directly inside **Claude Desktop, Claude Code, Cursor, or any MCP client** — with **zero network calls, zero bank passwords, and zero cloud uploads**.

## Why `selfaudit-mcp`?

- **Zero Plaid / Zero Bank Logins:** Reads exported bank/card CSV files directly on your machine.
- **Zero Dependencies:** Pure Python 3 standard library (`server.py` makes zero outbound network requests).
- **Two Instant Tools:**
  - `detect_subscriptions` — Detects weekly, biweekly, monthly, quarterly, and annual recurring charges, calculates estimated annualized spend, and flags sneaky price hikes (`old → new`).
  - `summarize_cashflow` — Computes monthly inflow, outflow, net cashflow, and top 15 spend merchants.

## Quick Install

```bash
git clone https://github.com/synsur/selfaudit-mcp.git
cd selfaudit-mcp
python3 -m unittest discover -s tests
```

### Claude Code Plugin (2-Line Install)

```bash
/plugin marketplace add synsur/selfaudit-mcp
/plugin install selfaudit-local-finance@selfaudit
```

### Claude Desktop / Cursor / Manual MCP (`.mcp.json` or `claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "selfaudit": {
      "command": "python3",
      "args": ["/absolute/path/to/selfaudit-mcp/server.py"]
    }
  }
}
```

### Claude Code / Agent Skill
Copy `SKILL.md` into your skills directory (`~/.claude/skills/selfaudit-local-finance/SKILL.md` or `.agents/skills/selfaudit-local-finance/SKILL.md`).

## Example Prompts
- *"Audit `~/Downloads/chase-2026.csv` for recurring subscriptions and flag any sneaky price hikes."*
- *"Summarize my monthly inflow, outflow, and top 10 merchants from `~/Downloads/amex.csv` locally."*

## Companion Offline Web Suite (13 Free Browser Tools)
Need interactive **Bank PDF → CSV conversion**, **Sankey cashflow visuals**, or **2026 Money Wrapped** — running 100% client-side in Airplane Mode (`connect-src 'self'`)?

Visit **[https://selfaudit.org](https://selfaudit.org)**.

## Disclaimer & License
Educational financial-data utility only — not individualized financial advice. MIT Licensed.
