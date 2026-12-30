"""Checks for the MCP server docs, config, workflow inputs and Node tests."""

import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MCP_DIR = os.path.join(ROOT, "mcp")
MCP_DOC = os.path.join(ROOT, "docs", "MCP.md")
PLATFORM_DOC = os.path.join(ROOT, "docs", "PLATFORM.md")
BACKTEST_WORKFLOW = os.path.join(ROOT, ".github", "workflows", "backtest.yml")
NPM = shutil.which("npm")

TOOLS = [
    "paper_bot_list_bots",
    "paper_bot_get_bot",
    "paper_bot_get_scorecard",
    "paper_bot_list_trades",
    "paper_bot_get_news",
    "paper_bot_get_latest_research",
    "paper_bot_tick_now",
    "paper_bot_pause_bot",
    "paper_bot_resume_bot",
    "paper_bot_add_bot",
    "paper_bot_edit_bot",
    "paper_bot_delete_bot",
    "paper_bot_run_backtest",
]


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class McpDocsAndConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = read(MCP_DOC)
        cls.platform = read(PLATFORM_DOC)
        cls.workflow = read(BACKTEST_WORKFLOW)
        cls.wrangler = read(os.path.join(MCP_DIR, "wrangler.toml"))
        cls.package = json.loads(read(os.path.join(MCP_DIR, "package.json")))

    def test_docs_list_every_tool_and_its_inputs(self):
        for tool in TOOLS:
            self.assertIn(tool, self.doc, f"{tool} missing from docs/MCP.md")
            self.assertIn(tool, read(os.path.join(MCP_DIR, "src", "tools.ts")), f"{tool} missing from tools.ts")
        for token in (
            "bot_id", "trade_limit", "limit", "offset", "run_id", "force", "reason",
            "changes", "confirm_risk_change", "confirm_leverage_ceiling_change",
            "confirm_strategy_change", "settings", "split", "request_name",
            "response_format",
        ):
            self.assertIn(token, self.doc, f"input {token} missing from docs/MCP.md")
        tools_src = read(os.path.join(MCP_DIR, "src", "tools.ts"))
        for field in ("entry_ma", "exit_ma", "breakout", "slope_lb", "stop_mode", "stop_value", "regime", "timeframe"):
            self.assertIn(field, self.doc, f"backtest setting {field} missing from docs/MCP.md")
            self.assertIn(field, tools_src, f"backtest setting {field} missing from tools.ts")
        self.assertIn("readOnlyHint: true", tools_src)
        self.assertIn("example call", self.doc.lower())

    def test_docs_cover_deploy_secrets_permissions_and_client_connection(self):
        for token in (
            "MCP_BEARER_TOKEN", "GITHUB_TOKEN", "npx wrangler login", "npm ci",
            "npx wrangler secret put MCP_BEARER_TOKEN", "npx wrangler secret put GITHUB_TOKEN",
            "npx wrangler deploy", "Actions: Read and write", "Contents: Read and write",
            "Only select repositories", "kraken-paper-bot", "Metadata: Read-only",
            "Authorization: Bearer <MCP_BEARER_TOKEN>", "workers.dev/mcp",
            "Streamable HTTP", "paper-bot-mcp", "kraken-paper-bot-mcp",
        ):
            self.assertIn(token, self.doc, f"{token!r} missing from docs/MCP.md")
        # No real-looking token or secret value in the docs.
        self.assertNotIn("ghp_", self.doc)
        self.assertNotIn("github_pat_", self.doc)

    def test_platform_has_mcp_steps_beside_external_ticker(self):
        ticker = self.platform.index("External ticker: the owner's setup steps")
        mcp = self.platform.index("AI assistant (MCP server): the owner's setup steps")
        after = self.platform.index("How bots work alone and together")
        self.assertLess(ticker, mcp)
        self.assertLess(mcp, after)
        section = self.platform[mcp:after]
        self.assertIn("docs/MCP.md", section)
        self.assertIn("MCP_BEARER_TOKEN", section)
        self.assertIn("GITHUB_TOKEN", section)
        self.assertIn("npx wrangler deploy", section)

    def test_wrangler_and_package_use_sdk_v2_worker(self):
        self.assertEqual(self.package["name"], "kraken-paper-bot-mcp-server")
        self.assertIn("@modelcontextprotocol/server", self.package["dependencies"])
        self.assertNotIn("@modelcontextprotocol/sdk", self.package["dependencies"])
        self.assertIn("wrangler", self.package["devDependencies"])
        self.assertIn('name = "kraken-paper-bot-mcp"', self.wrangler)
        self.assertIn('main = "src/index.ts"', self.wrangler)
        self.assertIn('GITHUB_REPO = "mkuhtze-code/kraken-paper-bot"', self.wrangler)
        self.assertIn('GITHUB_BRANCH = "main"', self.wrangler)
        self.assertIn("nodejs_compat", self.wrangler)
        index_src = read(os.path.join(MCP_DIR, "src", "index.ts"))
        self.assertIn("createMcpHandler", index_src)
        self.assertIn("legacy: \"stateless\"", index_src)
        self.assertIn("responseMode: \"json\"", index_src)
        tools_src = read(os.path.join(MCP_DIR, "src", "tools.ts"))
        self.assertIn('from "@modelcontextprotocol/server"', tools_src)
        # Secrets stay out of the Worker config and repo files.
        self.assertNotIn("MCP_BEARER_TOKEN =", self.wrangler)
        self.assertNotIn("GITHUB_TOKEN =", self.wrangler)
        self.assertFalse(os.path.exists(os.path.join(MCP_DIR, ".dev.vars")))

    def test_backtest_workflow_has_settings_inputs_and_request_output(self):
        for token in (
            "settings:", "split:", "request_name:", "workflow_dispatch:",
            "--settings-json", "--split", "--out",
            "data/backtest/requests", "data/backtest/results.json",
            "workflow_dispatch", "contents: write",
        ):
            self.assertIn(token, self.workflow, f"{token!r} missing from backtest workflow")
        for field in ("entry_ma", "exit_ma", "breakout", "slope_lb", "stop_mode", "stop_value", "regime", "timeframe"):
            self.assertIn(field, self.workflow)
        # Default run must still call backtest.py without --out when settings are {} and split is false.
        self.assertIn("python3 backtest.py \"${ARGS[@]}\" --settings-json", self.workflow)

    @unittest.skipUnless(NPM and os.path.isdir(os.path.join(MCP_DIR, "node_modules")), "MCP dependencies are not installed")
    def test_node_tool_schema_auth_and_validation_tests_pass(self):
        proc = subprocess.run(
            [NPM, "--prefix", "mcp", "test"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=180,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout[-4000:] + "\n" + proc.stderr[-4000:])
        for label in (
            "auth: missing, wrong, missing secret",
            "auth: missing GITHUB_TOKEN",
            "tools/list: schemas",
            "read tools: list bots",
            "research tool: latest run summary",
            "act tools: tick, pause, resume",
            "add bot: validates schema",
            "edit bot: refuses unknown fields",
            "delete bot: archives state and open trade record",
            "run backtest: dispatches backtest.yml",
            "validation parity: real data/bots.json passes",
            "github client: cache, ETag 304",
        ):
            self.assertIn(label, proc.stdout, f"expected Node test missing: {label}")
        self.assertIn("fail 0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
