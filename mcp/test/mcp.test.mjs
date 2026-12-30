import assert from "node:assert/strict";
import test from "node:test";
import { Client, StreamableHTTPClientTransport } from "@modelcontextprotocol/client";
import worker, { handleRequest } from "../dist/index.js";
import { validateBotEntry, normalizeRegistryDoc } from "../dist/bots.js";
import { GitHubClient, ReadCache, SlidingWindowLimiter } from "../dist/github.js";
import { ConfigError, RateLimitError } from "../dist/errors.js";

const TOKEN = "test-mcp-secret-token";
const GH_TOKEN = "ghp_fake_token_do_not_echo";

const REGISTRY = {
  version: 1,
  bots: [
    {
      id: "crypto-xrp",
      name: "Crypto XRP",
      market: "crypto",
      symbol: "XRP/USD",
      data_source: "kraken",
      enabled: true,
      wallet: 10000,
      profile: "crypto",
      leverage: 1,
      leverage_max: 5,
      maker_entry: false,
    },
    {
      id: "crypto-btc-day",
      name: "Crypto BTC Day",
      market: "crypto",
      symbol: "BTC/USD",
      data_source: "kraken",
      timeframe: "15m",
      strategy: "daytrade",
      profile: "crypto-daytrade",
      leverage: 2,
      leverage_max: 50,
      risk_mode: "usd",
      risk_value: 250,
      day_entry: "confirm2",
      day_exit: "filter_flip",
      maker_entry: false,
      enabled: true,
      wallet: 10000,
    },
  ],
};

const DASHBOARD = {
  generated_at: "2026-12-30T00:00:00Z",
  global_paused: false,
  scorecard_rules: {
    pause: { drawdown_pct: 25, loss_cap_used_pct: 90, min_trades_for_negative_return: 10, days_without_closed_trade: 14 },
    grades: { strong: { min_trades: 10, min_profit_factor: 1.5, max_drawdown_pct: 10, min_return_pct: 0 }, weak: { profit_factor_below: 1.25, max_drawdown_pct: 12, days_without_closed_trade: 7 } },
  },
  scorecards: [
    {
      id: "crypto-btc-day",
      name: "Crypto BTC Day",
      grade: "weak",
      grade_label: "WEAK",
      reason: "Weak: return -1.00% over 1 closed trade(s); a negative return auto-pauses at 10 trades.",
      return_pct: -1.0,
      profit_factor_display: "inf",
      win_rate_pct: null,
      trades: 1,
      trades_per_week: 0.5,
      max_drawdown_pct: 1.0,
      fees_pct_of_start: 0.02,
      slippage_pct_of_start: 0.0,
      days_without_trade: 0.5,
      auto_pause: { exempt: false, eligible: true, would_pause: false, rule: null, reason: "", numbers: {} },
    },
    {
      id: "crypto-xrp",
      name: "Crypto XRP",
      grade: "ok",
      grade_label: "OK",
      reason: "OK: +5.00% over 2 closed trade(s), profit factor 1.50, 0.5% max drawdown; 10 trades needed for strong or failing.",
      return_pct: 5.0,
      profit_factor_display: "1.50",
      win_rate_pct: 50.0,
      trades: 2,
      trades_per_week: 1.0,
      max_drawdown_pct: 0.5,
      fees_pct_of_start: 0.02,
      slippage_pct_of_start: 0.0,
      days_without_trade: 0.2,
      auto_pause: { exempt: false, eligible: true, would_pause: false, rule: null, reason: "", numbers: {} },
    },
  ],
  auto_pauses: [
    { time: "2026-12-30T00:00:00Z", bot: "old-bot", rule: "drawdown", reason: "Auto-paused: drawdown 26.00% reached the 25% kill level.", numbers: { drawdown_pct: 26.0, limit_pct: 25 } },
  ],
  bots: [
    {
      id: "crypto-xrp",
      equity: 10500,
      paused: false,
      open_positions: [{ pair: "XRP/USD", side: "long", qty: 100, entry_price: 0.7, pnl: 12.5 }],
      last_check: { time: "2026-12-30T00:00:00Z", ok: true, errors: [] },
      settings: { leverage: 1, risk_mode: "pct", risk_value: 0.01 },
      profile_label: "crypto: 4h test",
      ai: { note: "Mock AI note", at: "2026-12-30T00:00:00Z" },
    },
    {
      id: "crypto-btc-day",
      equity: 9900,
      paused: true,
      open_positions: [],
      last_check: { time: "2026-12-30T00:00:00Z", ok: true, errors: [] },
      settings: { leverage: 2, risk_mode: "usd", risk_value: 250 },
      profile_label: "day trade test",
      ai: {},
    },
  ],
};

const XRP_STATE = {
  version: 1,
  mode: "paper",
  cash: 10500,
  positions: {},
  trades: [
    { id: "t1", pair: "XRP/USD", side: "long", exit_time: "2026-12-29T01:00:00Z", exit_kind: "trend_break", pnl: 4, fees: 1 },
    { id: "t2", pair: "XRP/USD", side: "long", exit_time: "2026-12-30T02:00:00Z", exit_kind: "stop", pnl: -3, fees: 1 },
  ],
  last_check: { time: "2026-12-30T00:00:00Z" },
  rules_version: 2,
  profile: "crypto",
  paused: false,
};

const DAY_STATE = {
  version: 1,
  mode: "paper",
  cash: 9900,
  positions: {},
  trades: [
    { id: "t3", pair: "BTC/USD", side: "long", exit_time: "2026-12-30T01:00:00Z", exit_kind: "filter_flip", pnl: 8, fees: 2 },
  ],
  last_check: { time: "2026-12-30T00:00:00Z" },
  rules_version: 2,
  profile: "crypto-daytrade",
  paused: true,
};

const XRP_NEWS = {
  seen: [],
  items: [
    { title: "XRP item 1", link: "https://example.test/1", source: "Example", published: "Mon, 29 Dec 2026 10:00:00 GMT", matched: "XRP/USD" },
    { title: "XRP item 2", link: "https://example.test/2", source: "Example", published: "Tue, 30 Dec 2026 10:00:00 GMT", matched: "XRP/USD" },
    { title: "XRP item 3", link: "https://example.test/3", source: "Example", published: "Tue, 30 Dec 2026 11:00:00 GMT", matched: "XRP/USD" },
  ],
  last_fetch_ts: 1798580985,
  ai: {},
  updated_at: "2026-12-30T00:00:00Z",
};

const RESEARCH_INDEX = {
  format: "btpage-1",
  research: [
    {
      run_id: "carry-crypto-20261230-1",
      created_at: "2026-12-30T04:23:52Z",
      rule: "carry",
      rule_label: "Funding carry",
      market: "crypto",
      timeframe: "1d",
      symbols: ["BTC/USD"],
      variants_tried: 2,
      report: "data/research/carry-crypto-20261230-1.md",
    },
    {
      run_id: "oi-crypto-20261230-1",
      created_at: "2026-12-30T04:23:52Z",
      rule: "oi",
      rule_label: "Open-interest regime",
      market: "crypto",
      timeframe: "1d",
      symbols: ["BTC/USD", "ETH/USD"],
      variants_tried: 3,
      report: "data/research/oi-crypto-20261230-1.md",
    },
  ],
};

const RESEARCH_OI = {
  format: "research-1",
  run_id: "oi-crypto-20261230-1",
  created_at: "2026-12-30T04:23:52Z",
  rule: "oi",
  rule_label: "Open-interest regime",
  market: "crypto",
  timeframe: "1d",
  symbols: ["BTC/USD", "ETH/USD"],
  variants_tried: 3,
  population_per_generation: 3,
  generations_run: 1,
  stop_reason: "the whole bounded space was tried",
  blocks: { tune: ["2025-01-01", "2026-01-01"] },
  bounds: { settings: [{ name: "mode" }] },
  summary: {
    tune: { median: -21.6, p10: -70.7, p90: 0, beat_fees_share: 0.0833, worst_drawdown: 94.03 },
    prove: { median: -7.6, p10: -61.1, p90: 93.1, beat_fees_share: 0.2083, worst_drawdown: 81.56 },
    fitness: { median: -22.99, p10: -70.7, p90: 0, beat_fees_share: 0.0417, worst_drawdown: 94.03 },
  },
  variants: [
    { id: "V0001", generation: 0, params: { mode: "gate" }, tune: { score: -10, dd: 20, trades: 5 }, prove: { score: -5, dd: 10, trades: 3 }, fitness: -10 },
    { id: "V0002", generation: 0, params: { mode: "standalone" }, tune: { score: 46.07, dd: 56, trades: 9 }, prove: { score: 21.54, dd: 30, trades: 4 }, fitness: 21.54 },
    { id: "V0003", generation: 1, params: { mode: "gate", funding_mode: "perp" }, tune: { score: -8, dd: 40, trades: 8 }, prove: { score: -9, dd: 20, trades: 5 }, fitness: -9 },
  ],
  proposal: null,
  proposal_file: null,
  sealed: null,
  spike: false,
  spike_reason: "No setting made money after fees on both the tune and the prove block. No proposal is written.",
};

const RESEARCH_CARRY = {
  format: "research-1",
  run_id: "carry-crypto-20261230-1",
  created_at: "2026-12-30T04:23:52Z",
  rule: "carry",
  rule_label: "Funding carry",
  market: "crypto",
  timeframe: "1d",
  symbols: ["BTC/USD"],
  variants_tried: 2,
  summary: {
    tune: { median: -90, p10: -100, p90: -70, beat_fees_share: 0, worst_drawdown: 100 },
    prove: { median: -21, p10: -76, p90: 1.8, beat_fees_share: 0.125, worst_drawdown: 100 },
    fitness: { median: -90, p10: -100, p90: -70, beat_fees_share: 0, worst_drawdown: 100 },
  },
  variants: [
    { id: "V0001", generation: 0, params: { hold: "1" }, tune: { score: 10, dd: 20, trades: 3 }, prove: { score: 5, dd: 10, trades: 2 }, fitness: 5 },
    { id: "V0002", generation: 0, params: { hold: "until_flip" }, tune: { score: -20, dd: 30, trades: 4 }, prove: { score: -15, dd: 25, trades: 3 }, fitness: -15 },
  ],
  proposal: { id: "V0001", settings: { hold: "1" }, settings_text: "hold 1", score: 5, tune: 10, prove: 5 },
  proposal_file: "data/proposals/carry-crypto-20261230-1.json",
  sealed: { opened_at: "2026-12-30T05:00:00Z", score: -12, hold_median: 20, dd: 40, beats_fees: false, beats_hold: false, variants_tried: 2 },
  spike: false,
  spike_reason: "",
};

function initialFiles() {
  return new Map([
    ["data/bots.json", JSON.stringify(REGISTRY, null, 2) + "\n"],
    ["docs/data/dashboard.json", JSON.stringify(DASHBOARD, null, 2) + "\n"],
    ["data/bots/crypto-xrp/state.json", JSON.stringify(XRP_STATE, null, 2) + "\n"],
    ["data/bots/crypto-btc-day/state.json", JSON.stringify(DAY_STATE, null, 2) + "\n"],
    ["data/bots/crypto-xrp/news.json", JSON.stringify(XRP_NEWS, null, 2) + "\n"],
    ["docs/data/backtest/index.json", JSON.stringify(RESEARCH_INDEX, null, 2) + "\n"],
    ["data/research/oi-crypto-20261230-1.json", JSON.stringify(RESEARCH_OI)],
    ["data/research/carry-crypto-20261230-1.json", JSON.stringify(RESEARCH_CARRY)],
  ]);
}

function decodeContentsPath(url) {
  const m = /\/contents\/([^?]+)/.exec(url);
  if (!m) return "";
  return m[1].split("/").map(decodeURIComponent).join("/");
}

class FakeGitHub {
  constructor(files = initialFiles()) {
    this.files = files;
    this.calls = [];
    this.shas = new Map();
    this.putCount = 0;
    this.failNext = null;
  }

  jsonResponse(status, body, headers = {}) {
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json", ...headers },
    });
  }

  fetch = async (input, init = {}) => {
    const url = String(input);
    const method = (init.method || "GET").toUpperCase();
    const headers = new Headers(init.headers || {});
    this.calls.push({ method, url, headers, body: init.body });
    if (this.failNext) {
      const fn = this.failNext;
      this.failNext = null;
      return fn(url, init, headers);
    }
    if (method === "GET" && url.includes("/contents/")) {
      const path = decodeContentsPath(url);
      if (!this.files.has(path)) {
        const prefix = `${path}/`;
        const children = [...this.files.keys()].filter((k) => k.startsWith(prefix));
        if (children.length) {
          return this.jsonResponse(200, children.map((k) => ({
            name: k.slice(prefix.length),
            path: k,
            type: "file",
            sha: this.shas.get(k) || `sha-${k}`,
          })));
        }
        return this.jsonResponse(404, { message: "Not Found" });
      }
      const text = this.files.get(path);
      const accept = headers.get("accept") || "";
      if (accept.includes("raw")) {
        return new Response(text, {
          status: 200,
          headers: { "Content-Type": "application/vnd.github.raw+json", ETag: `"etag-${path}"` },
        });
      }
      const sha = this.shas.get(path) || `sha-${path}`;
      return this.jsonResponse(200, {
        sha,
        content: Buffer.from(text, "utf8").toString("base64"),
      });
    }
    if (method === "PUT" && url.includes("/contents/")) {
      const path = decodeContentsPath(url);
      if (path === "data/bots.json") this.putCount += 1;
      const body = JSON.parse(String(init.body));
      const text = Buffer.from(body.content, "base64").toString("utf8");
      this.files.set(path, text);
      const sha = `new-sha-${this.putCount}-${this.files.size}`;
      this.shas.set(path, sha);
      return this.jsonResponse(200, {
        content: { sha },
        commit: { sha: `commit-${this.putCount ?? 0}` },
      });
    }
    if (method === "DELETE" && url.includes("/contents/")) {
      const path = decodeContentsPath(url);
      if (!this.files.has(path)) return this.jsonResponse(404, { message: "Not Found" });
      this.files.delete(path);
      this.shas.delete(path);
      return this.jsonResponse(200, { commit: { sha: "delete-commit" } });
    }
    if (method === "POST" && url.includes("/actions/workflows/")) {
      if (url.includes("missing.yml")) return this.jsonResponse(404, { message: "Not Found" });
      const m = /workflows\/([^/]+)\/dispatches/.exec(url);
      return new Response(null, { status: 204, headers: { "X-Workflow": m ? m[1] : "" } });
    }
    return this.jsonResponse(404, { message: "Not Found" });
  };
}

let repoCounter = 0;
function makeEnv(extra = {}) {
  repoCounter += 1;
  return {
    MCP_BEARER_TOKEN: TOKEN,
    GITHUB_TOKEN: GH_TOKEN,
    GITHUB_REPO: `test/repo-${repoCounter}`,
    GITHUB_BRANCH: "main",
    GITHUB_RATE_LIMIT_MAX: "100000",
    ...extra,
  };
}

async function withClient(fake, fn, envExtra = {}) {
  const env = makeEnv(envExtra);
  const prevFetch = globalThis.fetch;
  globalThis.fetch = fake.fetch;
  const fetchWithAuth = async (url, init = {}) => {
    const headers = new Headers(init.headers || {});
    headers.set("Authorization", `Bearer ${TOKEN}`);
    return worker.fetch(new Request(url, { ...init, headers }), env);
  };
  const transport = new StreamableHTTPClientTransport(new URL("https://mcp.example/mcp"), {
    fetch: fetchWithAuth,
  });
  const client = new Client({ name: "mcp-test", version: "1.0.0" }, { versionNegotiation: { mode: "auto" } });
  try {
    await client.connect(transport);
    await fn(client, fake, env);
  } finally {
    await client.close().catch(() => undefined);
    globalThis.fetch = prevFetch;
  }
}

function textOf(result) {
  return (result.content || []).map((c) => (c.type === "text" ? c.text : "")).join("\n");
}

test("auth: missing, wrong, missing secret, host and origin checks; no secret in errors", async () => {
  const env = makeEnv();
  const request = (headers = {}, path = "/mcp") =>
    new Request(`https://mcp.example${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream", ...headers },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/list" }),
    });

  const noAuth = await handleRequest(request(), env);
  assert.equal(noAuth.status, 401);
  let body = await noAuth.text();
  assert.match(body, /Missing bearer token/);
  assert.match(body, /Authorization: Bearer/);
  assert.ok(!body.includes(TOKEN));
  assert.ok(!body.includes("stack"));

  const wrong = await handleRequest(request({ Authorization: "Bearer wrong-token" }), env);
  assert.equal(wrong.status, 401);
  body = await wrong.text();
  assert.match(body, /Invalid bearer token/);
  assert.ok(!body.includes(wrong));

  const missingSecret = await handleRequest(request({ Authorization: `Bearer ${TOKEN}` }), makeEnv({ MCP_BEARER_TOKEN: "" }));
  assert.equal(missingSecret.status, 503);
  body = await missingSecret.text();
  assert.match(body, /MCP_BEARER_TOKEN/);
  assert.match(body, /wrangler secret put MCP_BEARER_TOKEN/);
  assert.ok(!body.includes("Error:"));
  assert.ok(!body.includes(" at "));

  const badOrigin = await handleRequest(request({ Authorization: `Bearer ${TOKEN}`, Origin: "https://evil.example" }), env);
  assert.equal(badOrigin.status, 403);
  assert.match(await badOrigin.text(), /Origin/);

  const badHost = await handleRequest(request({ Authorization: `Bearer ${TOKEN}`, Host: "evil.example" }), env);
  assert.equal(badHost.status, 403);
  assert.match(await badHost.text(), /Host/);
});

test("auth: missing GITHUB_TOKEN returns a clear tool error naming the secret, not a stack", async () => {
  const fake = new FakeGitHub();
  const env = makeEnv({ GITHUB_TOKEN: "" });
  const prevFetch = globalThis.fetch;
  globalThis.fetch = fake.fetch;
  try {
    const fetchWithAuth = async (url, init = {}) => {
      const headers = new Headers(init.headers || {});
      headers.set("Authorization", `Bearer ${TOKEN}`);
      return worker.fetch(new Request(url, { ...init, headers }), env);
    };
    const transport = new StreamableHTTPClientTransport(new URL("https://mcp.example/mcp"), { fetch: fetchWithAuth });
    const client = new Client({ name: "mcp-test", version: "1.0.0" }, { versionNegotiation: { mode: "auto" } });
    await client.connect(transport);
    const result = await client.callTool({ name: "paper_bot_list_bots", arguments: { response_format: "json" } });
    assert.equal(result.isError, true);
    const text = textOf(result);
    assert.match(text, /GITHUB_TOKEN Worker secret is not set/);
    assert.match(text, /wrangler secret put GITHUB_TOKEN/);
    assert.ok(!text.includes("stack"));
    await client.close();
  } finally {
    globalThis.fetch = prevFetch;
  }
});

test("tools/list: schemas, descriptions, read-only hints and no old SDK imports", async () => {
  const fake = new FakeGitHub();
  await withClient(fake, async (client) => {
    const { tools } = await client.listTools();
    const names = tools.map((t) => t.name).sort();
    assert.deepEqual(names, [
      "paper_bot_add_bot",
      "paper_bot_delete_bot",
      "paper_bot_edit_bot",
      "paper_bot_get_bot",
      "paper_bot_get_latest_research",
      "paper_bot_get_news",
      "paper_bot_get_scorecard",
      "paper_bot_list_bots",
      "paper_bot_list_trades",
      "paper_bot_pause_bot",
      "paper_bot_resume_bot",
      "paper_bot_run_backtest",
      "paper_bot_tick_now",
    ]);
    const readNames = new Set([
      "paper_bot_list_bots",
      "paper_bot_get_bot",
      "paper_bot_get_scorecard",
      "paper_bot_list_trades",
      "paper_bot_get_news",
      "paper_bot_get_latest_research",
    ]);
    for (const tool of tools) {
      assert.ok(tool.description && tool.description.length > 20, `${tool.name} needs a description`);
      assert.ok(tool.inputSchema && tool.inputSchema.type === "object", `${tool.name} needs an input schema`);
      assert.equal(tool.annotations?.readOnlyHint, readNames.has(tool.name), `${tool.name} readOnlyHint`);
      assert.equal(tool.annotations?.openWorldHint, true);
    }
    const getBot = tools.find((t) => t.name === "paper_bot_get_bot");
    assert.ok(getBot.inputSchema.properties.bot_id);
    assert.ok(getBot.inputSchema.properties.trade_limit);
    const edit = tools.find((t) => t.name === "paper_bot_edit_bot");
    assert.ok(edit.inputSchema.properties.confirm_risk_change);
    assert.ok(edit.inputSchema.properties.confirm_leverage_ceiling_change);
    assert.ok(edit.inputSchema.properties.confirm_strategy_change);
    const backtest = tools.find((t) => t.name === "paper_bot_run_backtest");
    assert.ok(backtest.inputSchema.properties.settings);
    assert.ok(backtest.inputSchema.properties.split);
  });
  assert.equal(fake.calls.length, 0, "tools/list must not call GitHub");
});

test("read tools: list bots, get bot, trades paging, news", async () => {
  const fake = new FakeGitHub();
  await withClient(fake, async (client) => {
    const list = await client.callTool({ name: "paper_bot_list_bots", arguments: { response_format: "json" } });
    assert.ok(!list.isError, textOf(list));
    const listed = list.structuredContent;
    assert.equal(listed.count, 2);
    const xrp = listed.bots.find((b) => b.id === "crypto-xrp");
    assert.equal(xrp.equity, 10500);
    assert.equal(xrp.state, "running");
    assert.equal(xrp.open_position_count, 1);
    assert.equal(xrp.open_positions[0].pair, "XRP/USD");
    assert.equal(xrp.last_check_time, "2026-12-30T00:00:00Z");
    const day = listed.bots.find((b) => b.id === "crypto-btc-day");
    assert.equal(day.state, "paused");
    const mdList = await client.callTool({ name: "paper_bot_list_bots", arguments: {} });
    assert.match(textOf(mdList), /Paper bots \(2\)/);

    const got = await client.callTool({
      name: "paper_bot_get_bot",
      arguments: { bot_id: "crypto-xrp", trade_limit: 1, response_format: "json" },
    });
    assert.ok(!got.isError, textOf(got));
    const bot = got.structuredContent;
    assert.equal(bot.bot_id, "crypto-xrp");
    assert.equal(bot.full_state.cash, 10500);
    assert.equal(bot.recent_trades.length, 1);
    assert.equal(bot.recent_trades[0].id, "t2", "recent trades newest first");
    assert.equal(bot.settings.leverage, 1);
    assert.equal(bot.config.profile, "crypto");
    assert.equal(bot.profile_label, "crypto: 4h test");

    const unknown = await client.callTool({ name: "paper_bot_get_bot", arguments: { bot_id: "nope" } });
    assert.equal(unknown.isError, true);
    assert.match(textOf(unknown), /Unknown bot id 'nope'/);
    assert.match(textOf(unknown), /crypto-xrp/);

    const cards = await client.callTool({ name: "paper_bot_get_scorecard", arguments: { response_format: "json" } });
    assert.ok(!cards.isError, textOf(cards));
    assert.equal(cards.structuredContent.count, 2);
    assert.equal(cards.structuredContent.scorecards[0].id, "crypto-btc-day");
    assert.equal(cards.structuredContent.scorecards[0].grade, "weak");
    assert.equal(cards.structuredContent.scorecards[1].grade, "ok");
    assert.equal(cards.structuredContent.thresholds.pause.drawdown_pct, 25);
    assert.equal(cards.structuredContent.auto_pauses[0].bot, "old-bot");
    const oneCard = await client.callTool({ name: "paper_bot_get_scorecard", arguments: { bot_id: "crypto-xrp", response_format: "json" } });
    assert.equal(oneCard.structuredContent.count, 1);
    assert.equal(oneCard.structuredContent.scorecards[0].id, "crypto-xrp");
    const cardMd = await client.callTool({ name: "paper_bot_get_scorecard", arguments: {} });
    assert.match(textOf(cardMd), /Bot scorecards \(2\)/);
    assert.match(textOf(cardMd), /Auto-pause log/);
    const badCard = await client.callTool({ name: "paper_bot_get_scorecard", arguments: { bot_id: "nope" } });
    assert.equal(badCard.isError, true);
    assert.match(textOf(badCard), /Unknown bot id 'nope'/);

    const trades1 = await client.callTool({
      name: "paper_bot_list_trades",
      arguments: { limit: 1, offset: 0, response_format: "json" },
    });
    assert.ok(!trades1.isError, textOf(trades1));
    assert.equal(trades1.structuredContent.total, 3);
    assert.equal(trades1.structuredContent.count, 1);
    assert.equal(trades1.structuredContent.trades[0].id, "t2");
    assert.equal(trades1.structuredContent.has_more, true);
    assert.equal(trades1.structuredContent.next_offset, 1);
    const trades2 = await client.callTool({
      name: "paper_bot_list_trades",
      arguments: { limit: 1, offset: 1, response_format: "json" },
    });
    assert.equal(trades2.structuredContent.trades[0].id, "t3");
    assert.equal(trades2.structuredContent.trades[0].bot_id, "crypto-btc-day");

    const news = await client.callTool({
      name: "paper_bot_get_news",
      arguments: { bot_id: "crypto-xrp", limit: 2, offset: 0, response_format: "json" },
    });
    assert.ok(!news.isError, textOf(news));
    assert.equal(news.structuredContent.total, 3);
    assert.equal(news.structuredContent.items.length, 2);
    assert.equal(news.structuredContent.has_more, true);
    assert.equal(news.structuredContent.ai.note, "Mock AI note");
    const newsMd = await client.callTool({ name: "paper_bot_get_news", arguments: { bot_id: "crypto-xrp", limit: 1 } });
    assert.match(textOf(newsMd), /More news: call again with offset=1/);
  });
});

test("research tool: latest run summary, leaderboard, rejected markers, run selection and paging", async () => {
  const fake = new FakeGitHub();
  await withClient(fake, async (client) => {
    const latest = await client.callTool({
      name: "paper_bot_get_latest_research",
      arguments: { limit: 2, offset: 0, response_format: "json" },
    });
    assert.ok(!latest.isError, textOf(latest));
    const data = latest.structuredContent;
    assert.equal(data.summary.run_id, "oi-crypto-20261230-1", "latest tie breaks by run_id");
    assert.match(data.summary.verdict, /^REJECT — no proposal/);
    assert.equal(data.summary.proposal, null);
    assert.equal(data.summary.sealed, null);
    assert.equal(data.summary.variants_tried, 3);
    assert.ok(data.summary.bounds);
    assert.equal(data.leaderboard.total, 3);
    assert.equal(data.leaderboard.count, 2);
    assert.equal(data.leaderboard.has_more, true);
    assert.equal(data.leaderboard.next_offset, 2);
    assert.equal(data.leaderboard.rows[0].variant_id, "V0002");
    assert.equal(data.leaderboard.rows[0].fitness_pct, 21.54);
    assert.equal(data.leaderboard.rows[0].rejected, true);
    assert.match(data.leaderboard.rows[0].status, /rejected/);

    const md = await client.callTool({
      name: "paper_bot_get_latest_research",
      arguments: { limit: 1 },
    });
    assert.match(textOf(md), /Latest research run: oi-crypto-20261230-1/);
    assert.match(textOf(md), /Verdict: \*\*REJECT/);
    assert.match(textOf(md), /More rows: call again with offset=1/);

    const carry = await client.callTool({
      name: "paper_bot_get_latest_research",
      arguments: { run_id: "carry-crypto-20261230-1", response_format: "json" },
    });
    assert.ok(!carry.isError, textOf(carry));
    assert.equal(carry.structuredContent.summary.run_id, "carry-crypto-20261230-1");
    assert.match(carry.structuredContent.summary.verdict, /REJECT — sealed block failed/);
    const chosenRow = carry.structuredContent.leaderboard.rows.find((r) => r.variant_id === "V0001");
    assert.equal(chosenRow.chosen, true);
    assert.equal(chosenRow.rejected, true);
    assert.match(chosenRow.status, /sealed block failed/);
    assert.equal(carry.structuredContent.summary.sealed.booleans ?? false, false);

    const bad = await client.callTool({
      name: "paper_bot_get_latest_research",
      arguments: { run_id: "no-such-run" },
    });
    assert.equal(bad.isError, true);
    assert.match(textOf(bad), /Available runs: carry-crypto/);
  });
});

test("act tools: tick, pause, resume dispatch the right workflow inputs and return what was sent", async () => {
  const fake = new FakeGitHub();
  await withClient(fake, async (client) => {
    const tick = await client.callTool({ name: "paper_bot_tick_now", arguments: { response_format: "json" } });
    assert.ok(!tick.isError, textOf(tick));
    assert.equal(tick.structuredContent.workflow, "bot.yml");
    assert.deepEqual(tick.structuredContent.inputs, { mode: "run", force: "true" });
    assert.equal(tick.structuredContent.ref, "main");
    assert.match(tick.structuredContent.run_url, /actions\/workflows\/bot\.yml$/);

    const pause = await client.callTool({
      name: "paper_bot_pause_bot",
      arguments: { bot_id: "crypto-xrp", reason: "test pause", response_format: "json" },
    });
    assert.ok(!pause.isError, textOf(pause));
    assert.equal(pause.structuredContent.bot_id, "crypto-xrp");
    assert.deepEqual(pause.structuredContent.inputs, { mode: "pause", bot: "crypto-xrp", reason: "test pause" });

    const resume = await client.callTool({
      name: "paper_bot_resume_bot",
      arguments: { bot_id: "crypto-xrp", response_format: "json" },
    });
    assert.ok(!resume.isError, textOf(resume));
    assert.equal(resume.structuredContent.bot_id, "crypto-xrp");
    assert.deepEqual(resume.structuredContent.inputs, { mode: "resume", bot: "crypto-xrp" });

    const before = fake.calls.length;
    const unknown = await client.callTool({ name: "paper_bot_pause_bot", arguments: { bot_id: "no-such-bot" } });
    assert.equal(unknown.isError, true);
    assert.match(textOf(unknown), /Unknown bot id/);
    assert.equal(fake.calls.length, before, "unknown bot must not dispatch");

    const dispatches = fake.calls.filter((c) => c.method === "POST" && c.url.includes("/dispatches"));
    assert.equal(dispatches.length, 3);
    assert.equal(JSON.parse(dispatches[0].body).ref, "main");
    assert.equal(JSON.parse(dispatches[1].body).inputs.mode, "pause");
    assert.equal(JSON.parse(dispatches[2].body).inputs.mode, "resume");
  });
});

test("add bot: validates schema, refuses unknown fields and duplicates, writes through GitHub API", async () => {
  const fake = new FakeGitHub();
  await withClient(fake, async (client) => {
    const unknown = await client.callTool({
      name: "paper_bot_add_bot",
      arguments: {
        bot: {
          id: "stock-msft",
          name: "Stock MSFT",
          market: "stock",
          symbol: "MSFT",
          data_source: "yahoo",
          fee: 0.001,
        },
      },
    });
    assert.equal(unknown.isError, true);
    assert.match(textOf(unknown), /unknown field 'fee'/);
    assert.equal(fake.putCount, 0, "unknown field must not write");

    const badLev = await client.callTool({
      name: "paper_bot_add_bot",
      arguments: {
        bot: {
          id: "crypto-sol",
          name: "Sol",
          market: "crypto",
          symbol: "SOL/USD",
          data_source: "kraken",
          leverage: 10,
          leverage_max: 5,
        },
      },
    });
    assert.equal(badLev.isError, true);
    assert.match(textOf(badLev), /leverage 10 is above this bot's leverage_max of 5/);

    const duplicate = await client.callTool({
      name: "paper_bot_add_bot",
      arguments: {
        bot: {
          id: "crypto-xrp",
          name: "Dup",
          market: "crypto",
          symbol: "XRP/USD",
          data_source: "kraken",
        },
      },
    });
    assert.equal(duplicate.isError, true);
    assert.match(textOf(duplicate), /already exists/);

    const added = await client.callTool({
      name: "paper_bot_add_bot",
      arguments: {
        bot: {
          id: "stock-msft",
          name: "Stock MSFT",
          market: "stock",
          symbol: "MSFT",
          data_source: "yahoo",
          wallet: 5000,
          enabled: true,
        },
        response_format: "json",
      },
    });
    assert.ok(!added.isError, textOf(added));
    assert.equal(added.structuredContent.bot_id, "stock-msft");
    assert.equal(added.structuredContent.bot.profile, "stock");
    assert.equal(added.structuredContent.bot.timeframe, "1d");
    const saved = JSON.parse(fake.files.get("data/bots.json"));
    assert.equal(saved.bots.length, 3);
    const entry = saved.bots.find((b) => b.id === "stock-msft");
    assert.equal(entry.symbol, "MSFT");
    assert.equal(entry.leverage_max, 5);
    assert.ok(!("fee" in entry));
  });
});

test("edit bot: refuses unknown fields, unleaded risk/ceiling/strategy changes, leverage above ceiling, and applies confirmed edits", async () => {
  const fake = new FakeGitHub();
  await withClient(fake, async (client) => {
    const unknown = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: { bot_id: "crypto-xrp", changes: { taker_fee: 0.001 } },
    });
    assert.equal(unknown.isError, true);
    assert.match(textOf(unknown), /unknown field 'taker_fee'/);
    assert.equal(fake.putCount, 0);

    const idChange = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: { bot_id: "crypto-xrp", changes: { id: "crypto-other" } },
    });
    assert.equal(idChange.isError, true);
    assert.match(textOf(idChange), /bot id cannot be changed/);

    const risk = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: { bot_id: "crypto-xrp", changes: { risk_value: 0.02 } },
    });
    assert.equal(risk.isError, true);
    assert.match(textOf(risk), /confirm_risk_change=true/);
    assert.equal(fake.putCount, 0);

    const ceiling = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: { bot_id: "crypto-xrp", changes: { leverage_max: 10 } },
    });
    assert.equal(ceiling.isError, true);
    assert.match(textOf(ceiling), /confirm_leverage_ceiling_change=true/);

    const strategy = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: { bot_id: "crypto-xrp", changes: { timeframe: "1h" } },
    });
    assert.equal(strategy.isError, true);
    assert.match(textOf(strategy), /confirm_strategy_change=true/);
    assert.match(textOf(strategy), /timeframe/);

    const aboveCeiling = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: { bot_id: "crypto-xrp", changes: { leverage: 8 } },
    });
    assert.equal(aboveCeiling.isError, true);
    assert.match(textOf(aboveCeiling), /above this bot's current ceiling of 5/);

    const aboveCeilingEvenConfirmed = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: {
        bot_id: "crypto-xrp",
        changes: { leverage: 8 },
        confirm_risk_change: true,
      },
    });
    assert.equal(aboveCeilingEvenConfirmed.isError, true);
    assert.match(textOf(aboveCeilingEvenConfirmed), /above this bot's current ceiling of 5/);

    const noteEdit = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: {
        bot_id: "crypto-xrp",
        changes: { note: "edited note", enabled: false },
        response_format: "json",
      },
    });
    assert.ok(!noteEdit.isError, textOf(noteEdit));
    assert.deepEqual(noteEdit.structuredContent.changed_fields.sort(), ["enabled", "note"]);
    assert.equal(noteEdit.structuredContent.bot.note, "edited note");

    const raised = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: {
        bot_id: "crypto-xrp",
        changes: { leverage: 8, leverage_max: 10 },
        confirm_risk_change: true,
        confirm_leverage_ceiling_change: true,
        response_format: "json",
      },
    });
    assert.ok(!raised.isError, textOf(raised));
    assert.equal(raised.structuredContent.bot.leverage, 8);
    assert.equal(raised.structuredContent.bot.leverage_max, 10);
    assert.ok(raised.structuredContent.changed_fields.includes("leverage"));
    assert.ok(raised.structuredContent.changed_fields.includes("leverage_max"));

    const riskConfirmed = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: {
        bot_id: "crypto-xrp",
        changes: { risk_mode: "usd", risk_value: 100 },
        confirm_risk_change: true,
        response_format: "json",
      },
    });
    assert.ok(!riskConfirmed.isError, textOf(riskConfirmed));
    assert.equal(riskConfirmed.structuredContent.bot.risk_mode, "usd");
    assert.equal(riskConfirmed.structuredContent.bot.risk_value, 100);
    const saved = JSON.parse(fake.files.get("data/bots.json"));
    const xrp = saved.bots.find((b) => b.id === "crypto-xrp");
    assert.equal(xrp.risk_mode, "usd");
    assert.equal(xrp.leverage, 8);
    for (const call of fake.calls) {
      for (const value of call.headers.values()) {
        assert.ok(!value.includes(TOKEN), "MCP bearer token must not be sent to GitHub");
      }
    }
  });
});

test("delete bot: archives state and open trade record, removes from registry, refuses last bot", async () => {
  const fake = new FakeGitHub();
  await withClient(fake, async (client) => {
    const missing = await client.callTool({ name: "paper_bot_delete_bot", arguments: { bot_id: "no-such-bot" } });
    assert.equal(missing.isError, true);
    assert.match(textOf(missing), /Unknown bot id/);
    const del = await client.callTool({
      name: "paper_bot_delete_bot",
      arguments: { bot_id: "crypto-xrp", response_format: "json" },
    });
    assert.ok(!del.isError, textOf(del));
    const out = del.structuredContent;
    assert.equal(out.action, "delete");
    assert.equal(out.removed_from_registry, true);
    assert.match(out.archive_path, /^data\/deleted\/crypto-xrp-\d{8}T\d{6}Z$/);
    assert.ok(out.archived_files.includes("state.json"));
    assert.ok(out.archived_files.includes("news.json"));
    assert.ok(out.archived_files.includes("open_positions.json"));
    assert.ok(fake.files.has(`${out.archive_path}/state.json`));
    assert.ok(fake.files.has(`${out.archive_path}/open_positions.json`));
    assert.ok(!fake.files.has("data/bots/crypto-xrp/state.json"));
    const saved = JSON.parse(fake.files.get("data/bots.json"));
    assert.deepEqual(saved.bots.map((b) => b.id), ["crypto-btc-day"]);
    const list = await client.callTool({ name: "paper_bot_list_bots", arguments: { response_format: "json" } });
    assert.equal(list.structuredContent.bots.some((b) => b.id === "crypto-xrp"), false);

    // The last remaining bot cannot be deleted.
    const last = await client.callTool({ name: "paper_bot_delete_bot", arguments: { bot_id: "crypto-btc-day" } });
    assert.equal(last.isError, true);
    assert.match(textOf(last), /last bot/i);
    assert.equal(JSON.parse(fake.files.get("data/bots.json")).bots.length, 1);
  });
});

test("run backtest: dispatches backtest.yml with validated settings as inputs, refuses fee/risk/leverage keys", async () => {
  const fake = new FakeGitHub();
  await withClient(fake, async (client) => {
    const fee = await client.callTool({
      name: "paper_bot_run_backtest",
      arguments: { settings: { fee: 0.001 } },
    });
    assert.equal(fee.isError, true);
    assert.match(textOf(fee), /Unknown backtest setting\(s\) 'fee'/);
    assert.match(textOf(fee), /Fees, risk rules, leverage/);
    assert.equal(fake.calls.length, 0);

    const badRange = await client.callTool({
      name: "paper_bot_run_backtest",
      arguments: { settings: { entry_ma: 5 } },
    });
    assert.equal(badRange.isError, true);
    assert.match(textOf(badRange), /entry_ma must be a whole number from 20 to 200/);

    const custom = await client.callTool({
      name: "paper_bot_run_backtest",
      arguments: {
        settings: { entry_ma: 50, exit_ma: 110, timeframe: "1d", stop_mode: "atr", stop_value: 2.5 },
        split: true,
        request_name: "my-backtest-1",
        response_format: "json",
      },
    });
    assert.ok(!custom.isError, textOf(custom));
    assert.equal(custom.structuredContent.workflow, "backtest.yml");
    assert.deepEqual(custom.structuredContent.inputs, {
      settings: JSON.stringify({ entry_ma: 50, exit_ma: 110, stop_mode: "atr", stop_value: 2.5, timeframe: "1d" }),
      split: "true",
      request_name: "my-backtest-1",
    });
    assert.equal(custom.structuredContent.output_file, "data/backtest/requests/my-backtest-1.json");
    assert.equal(custom.structuredContent.ref, "main");
    const post = fake.calls.find((c) => c.method === "POST");
    assert.match(post.url, /actions\/workflows\/backtest\.yml\/dispatches$/);
    assert.equal(JSON.parse(post.body).inputs.split, "true");

    const plain = await client.callTool({
      name: "paper_bot_run_backtest",
      arguments: { response_format: "json" },
    });
    assert.ok(!plain.isError, textOf(plain));
    assert.equal(plain.structuredContent.inputs.settings, "{}");
    assert.equal(plain.structuredContent.output_file, "data/backtest/results.json");
    assert.match(plain.structuredContent.request_name, /^backtest-\d{14}$/);
  });
});

test("validation parity: real data/bots.json passes; leverage ceilings, profiles, day-exit and unknown fields are refused", async () => {
  const { readFile } = await import("node:fs/promises");
  const registryText = await readFile(new URL("../../data/bots.json", import.meta.url), "utf8");
  const registry = JSON.parse(registryText);
  const doc = normalizeRegistryDoc(registry);
  assert.equal(doc.bots.length, registry.bots.length);
  for (const raw of registry.bots) {
    assert.doesNotThrow(() => validateBotEntry(raw));
  }

  assert.throws(() => validateBotEntry({ ...REGISTRY.bots[0], fee: 0.001 }), /unknown field 'fee'/);
  assert.throws(() => validateBotEntry({ ...REGISTRY.bots[0], leverage: 6 }), /above this bot's leverage_max of 5/);
  assert.throws(() => validateBotEntry({ ...REGISTRY.bots[0], leverage_max: 51 }), /above the hard maximum of 50/);
  assert.throws(
    () => validateBotEntry({ ...REGISTRY.bots[1], day_exit: "target_2" }),
    /backtest variant only/,
  );
  assert.throws(
    () => validateBotEntry({ ...REGISTRY.bots[0], market: "stock", symbol: "NVDA", data_source: "yahoo" }),
    /profile 'crypto' is for market 'crypto'/,
  );
});

test("validation: stock bot ceiling limit and defaults", () => {
  assert.throws(
    () => validateBotEntry({ id: "stock-msft", market: "stock", symbol: "MSFT", data_source: "yahoo", leverage_max: 6 }),
    /stock bots have leverage_max at most 5/,
  );
  const bot = validateBotEntry({ id: "stock-msft", market: "stock", symbol: "MSFT", data_source: "yahoo" });
  assert.equal(bot.profile, "stock");
  assert.equal(bot.timeframe, "1d");
  assert.equal(bot.leverage, 2);
  assert.equal(bot.leverage_max, 5);
  assert.equal(bot.risk_mode, "pct");
  assert.equal(bot.risk_value, 0.01);
});

test("configurable bots: stocks alias, duration and loss cap on add/edit, clear symbol and timeframe blocks", async () => {
  const stock = validateBotEntry({
    id: "stock-aapl",
    name: "Stocks AAPL",
    market: "stocks",
    symbol: "AAPL",
    timeframe: "1d",
    duration_days: 2,
    loss_cap_usd: 500,
  });
  assert.equal(stock.market, "stock");
  assert.equal(stock.data_source, "yahoo");
  assert.equal(stock.duration_days, 2);
  assert.equal(stock.loss_cap_usd, 500);
  const fx = validateBotEntry({ id: "forex-eur-1h", market: "forex", symbol: "EUR/USD", timeframe: "1h" });
  assert.equal(fx.data_source, "histdata");
  assert.equal(fx.profile, "forex");
  assert.throws(() => validateBotEntry({ id: "stock-btc", market: "stock", symbol: "BTC/USD" }), /no data for symbol/);
  assert.throws(() => validateBotEntry({ id: "stock-15m", market: "stock", symbol: "NVDA", timeframe: "15m" }), /stock/i);
  assert.throws(() => validateBotEntry({ id: "crypto-bad", market: "crypto", symbol: "XRP/USD", duration_days: 0 }), /duration_days must be greater than 0/);
  assert.throws(() => validateBotEntry({ id: "crypto-bad", market: "crypto", symbol: "XRP/USD", loss_cap_usd: -5 }), /loss_cap_usd must be greater than 0/);

  const fake = new FakeGitHub();
  await withClient(fake, async (client) => {
    const added = await client.callTool({
      name: "paper_bot_add_bot",
      arguments: {
        bot: {
          id: "stock-aapl",
          name: "Stocks AAPL",
          market: "stocks",
          symbol: "AAPL",
          duration_days: 2,
          loss_cap_usd: 500,
        },
        response_format: "json",
      },
    });
    assert.ok(!added.isError, textOf(added));
    assert.equal(added.structuredContent.bot.duration_days, 2);
    assert.equal(added.structuredContent.bot.loss_cap_usd, 500);
    assert.equal(added.structuredContent.bot.market, "stock");

    const edited = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: {
        bot_id: "stock-aapl",
        changes: { duration_days: 5, loss_cap_usd: 750 },
        response_format: "json",
      },
    });
    assert.ok(!edited.isError, textOf(edited));
    assert.equal(edited.structuredContent.bot.duration_days, 5);
    assert.equal(edited.structuredContent.bot.loss_cap_usd, 750);
    assert.deepEqual(edited.structuredContent.changed_fields.sort(), ["duration_days", "loss_cap_usd"]);

    const restarted = await client.callTool({
      name: "paper_bot_edit_bot",
      arguments: {
        bot_id: "stock-aapl",
        changes: { restart_token: "dashboard-2026-12-30" },
        response_format: "json",
      },
    });
    assert.ok(!restarted.isError, textOf(restarted));
    assert.equal(restarted.structuredContent.bot.restart_token, "dashboard-2026-12-30");
    const saved = JSON.parse(fake.files.get("data/bots.json"));
    const entry = saved.bots.find((b) => b.id === "stock-aapl");
    assert.equal(entry.duration_days, 5);
    assert.equal(entry.loss_cap_usd, 750);
    assert.equal(entry.restart_token, "dashboard-2026-12-30");
  });
});

test("github client: cache, ETag 304 revalidation, single-flight, rate limit and clear errors", async () => {
  let calls = 0;
  let etagSeen = null;
  let clock = 1000;
  const cache = new ReadCache(10);
  const limiter = new SlidingWindowLimiter(100, 60000, () => clock);
  const fetchImpl = async (url, init) => {
    calls += 1;
    const headers = new Headers(init.headers || {});
    const path = decodeContentsPath(String(url));
    if (path === "data/a.json") {
      if (headers.get("if-none-match") === '"a-etag"') {
        etagSeen = headers.get("if-none-match");
        return new Response(null, { status: 304 });
      }
      return new Response('{"a":1}', { status: 200, headers: { ETag: '"a-etag"' } });
    }
    if (path === "data/slow.json") {
      await new Promise((r) => setTimeout(r, 20));
      return new Response('{"slow":true}', { status: 200, headers: { ETag: '"slow-etag"' } });
    }
    if (path === "data/limited.json") {
      return new Response('{"ok":true}', { status: 200 });
    }
    if (path === "data/forbidden.json") {
      return new Response(JSON.stringify({ message: "Resource not accessible by personal access token" }), { status: 403 });
    }
    return new Response(JSON.stringify({ message: "Not Found" }), { status: 404 });
  };
  const client = new GitHubClient({
    token: GH_TOKEN,
    repo: "test/cache",
    branch: "main",
    fetchImpl,
    cache,
    limiter,
    now: () => clock,
  });

  const first = await client.readJson("data/a.json", 10000);
  assert.deepEqual(first, { a: 1 });
  const second = await client.readJson("data/a.json", 10000);
  assert.deepEqual(second, { a: 1 });
  assert.equal(calls, 1, "second read must come from cache");

  clock += 20000;
  const third = await client.readJson("data/a.json", 10000);
  assert.deepEqual(third, { a: 1 });
  assert.equal(calls, 2, "stale read revalidates with If-None-Match");
  assert.equal(etagSeen, '"a-etag"');

  const [slow1, slow2] = await Promise.all([
    client.readJson("data/slow.json", 10000),
    client.readJson("data/slow.json", 10000),
  ]);
  assert.deepEqual(slow1, { slow: true });
  assert.deepEqual(slow2, { slow: true });
  assert.equal(calls, 3, "concurrent reads share one request");

  // A small limiter stops bursts before they reach GitHub, but cached reads still work.
  let lowCalls = 0;
  const lowLimiter = new SlidingWindowLimiter(1, 60000, () => clock);
  const lowClient = new GitHubClient({
    token: GH_TOKEN,
    repo: "test/limit",
    fetchImpl: async () => {
      lowCalls += 1;
      return new Response('{"ok":true}', { status: 200, headers: { ETag: '"ok-etag"' } });
    },
    cache: new ReadCache(),
    limiter: lowLimiter,
    now: () => clock,
  });
  assert.deepEqual(await lowClient.readJson("data/same.json", 10000), { ok: true });
  assert.deepEqual(await lowClient.readJson("data/same.json", 10000), { ok: true });
  assert.equal(lowCalls, 1, "a cached read does not take a rate-limit slot");
  await assert.rejects(() => lowClient.readJson("data/other.json", 10000), (err) => {
    assert.ok(err instanceof RateLimitError);
    assert.match(err.message, /Too many GitHub requests/);
    assert.match(err.message, /Wait \d+ second/);
    return true;
  });
  assert.equal(lowCalls, 1, "a rate-limited call must not reach GitHub");
  clock += 61000;
  assert.deepEqual(await lowClient.readJson("data/other.json", 10000), { ok: true });
  assert.equal(lowCalls, 2);

  // Missing token is a clear config error and sends nothing.
  let noCall = 0;
  const noToken = new GitHubClient({
    token: "",
    repo: "test/no-token",
    fetchImpl: async () => {
      noCall += 1;
      return new Response("", { status: 200 });
    },
  });
  await assert.rejects(() => noToken.readJson("data/bots.json", 1000), (err) => {
    assert.ok(err instanceof ConfigError);
    assert.match(err.message, /GITHUB_TOKEN Worker secret is not set/);
    assert.ok(!err.message.includes(" at "));
    return true;
  });
  assert.equal(noCall, 0);

  // Permission errors name the token permissions and never echo the token.
  const forbiddenClient = new GitHubClient({
    token: GH_TOKEN,
    repo: "test/forbidden",
    fetchImpl: async (url) => fetchImpl(url, { headers: {} }),
    limiter: new SlidingWindowLimiter(100, 60000, () => clock),
    now: () => clock,
  });
  await assert.rejects(() => forbiddenClient.readJson("data/forbidden.json", 1000), (err) => {
    assert.match(err.message, /GITHUB_TOKEN does not have permission/);
    assert.match(err.message, /Actions: Read and write/);
    assert.match(err.message, /Contents: Read and write/);
    assert.ok(!err.message.includes(GH_TOKEN));
    assert.ok(!err.message.includes("stack"));
    return true;
  });
});
