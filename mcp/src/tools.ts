import { McpServer } from "@modelcontextprotocol/server";
import * as z from "zod/v4";
import {
  ALLOWED_BOT_FIELDS,
  assertKnownBotFields,
  botNotFoundMessage,
  normalizeRegistryDoc,
  serializeBot,
  validateBotEntry,
  type NormalizedBot,
} from "./bots.js";
import {
  BACKTEST_WORKFLOW,
  BOT_WORKFLOW,
  CHARACTER_LIMIT,
  REPO_FILES,
  TTL,
} from "./constants.js";
import {
  AppError,
  GitHubError,
  ValidationError,
  plainErrorMessage,
} from "./errors.js";
import { GitHubClient } from "./github.js";

type JsonObject = Record<string, unknown>;
type ResponseFormat = "markdown" | "json";

interface ToolResult {
  [key: string]: unknown;
  content: Array<{ type: "text"; text: string }>;
  structuredContent?: JsonObject;
  isError?: boolean;
}

const ResponseFormatSchema = z
  .enum(["markdown", "json"])
  .default("markdown")
  .describe("'markdown' for readable text, 'json' for structured data");

const BotInputSchema = z
  .looseObject({
    id: z.string().optional().describe("Unique id: lower-case letters, digits, dash; 2-32 chars. Cannot change later."),
    name: z.string().optional().describe("Display name on the dashboard"),
    market: z.string().optional().describe("crypto, stock (stocks accepted) or forex"),
    symbol: z
      .union([z.string(), z.array(z.string())])
      .optional()
      .describe("One supported symbol: crypto BTC/USD, ETH/USD, XRP/USD, SOL/USD, ADA/USD, DOGE/USD, AVAX/USD, LINK/USD, DOT/USD, LTC/USD, BCH/USD; forex EUR/USD, GBP/USD, USD/JPY; stock NVDA, AAPL, MSFT, AMZN, GOOGL, META, SPY"),
    data_source: z.string().optional().describe("Optional: kraken or binance (spot) for crypto, yahoo for stock and forex 1d, histdata for forex intraday and ORB (auto-chosen from market and timeframe when left out)"),
    source_symbol: z.string().optional().describe("Optional data-source ticker when it differs from symbol"),
    timeframe: z.string().optional().describe("Closed-candle size: 15m, 1h, 4h or 1d. Crypto and forex allow all four; stock is 1d only"),
    enabled: z.boolean().optional().describe("true runs the bot; false keeps it on the dashboard as OFF"),
    wallet: z.number().optional().describe("Paper wallet balance in virtual dollars"),
    profile: z.string().optional().describe("Rules profile: crypto, stock, forex, crypto-btceth-v2, crypto-daytrade, forex-orb"),
    strategy: z.string().optional().describe("trend (default), daytrade (crypto only) or orb (forex only)"),
    leverage: z.number().optional().describe("Leverage the calculator may use (1 to leverage_max, hard max 50)"),
    leverage_max: z.number().optional().describe("Per-bot ceiling (default 5; crypto up to 50; stock/forex up to 5)"),
    risk_mode: z.string().optional().describe("'pct' (fraction of equity) or 'usd' (dollars per trade)"),
    risk_value: z.number().optional().describe("Risk per trade: fraction for pct (max 0.10) or dollar amount for usd"),
    day_entry: z.string().optional().describe("Day trading entry: current, confirm2 or fresh4h"),
    day_exit: z.string().optional().describe("Day trading exit; live bots must use filter_flip"),
    maker_entry: z.boolean().optional().describe("true for maker limit entry (0.10%); false for taker market entry (0.10%)"),
    duration_days: z.number().nullable().optional().describe("Run length in days when created/enabled/restarted; null or omitted = no limit"),
    loss_cap_usd: z.number().nullable().optional().describe("Maximum loss in dollars from run-start equity, mark to market; null or omitted = no cap"),
    restart_token: z.string().optional().describe("Internal restart marker; set a new value to start a fresh loss cap and duration"),
    scorecard_exempt: z.boolean().optional().describe("true = this bot is part of a running pre-registered fixed test; it gets the scorecard but is not auto-paused during its test"),
    note: z.string().optional().describe("Short plain label shown on the bot page"),
    paused: z.boolean().optional().describe("Optional paused flag (pause/resume uses the workflow file switch)"),
  })
  .describe("Bot fields exactly as in data/bots.json. Unknown fields are refused.");

function isRecord(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asRecord(value: unknown): JsonObject {
  return isRecord(value) ? value : {};
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function asString(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function numOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function pct(value: unknown): string {
  const n = numOrNull(value);
  return n === null ? "n/a" : `${n.toFixed(2)}%`;
}

function money(value: unknown): string {
  const n = numOrNull(value);
  return n === null ? "n/a" : `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function toolError(error: unknown): ToolResult {
  return { isError: true, content: [{ type: "text", text: plainErrorMessage(error) }] };
}

async function runTool(fn: () => Promise<ToolResult>): Promise<ToolResult> {
  try {
    return await fn();
  } catch (error) {
    return toolError(error);
  }
}

function render(data: JsonObject, markdown: string, format: ResponseFormat): ToolResult {
  if (format === "json") {
    return {
      content: [{ type: "text", text: JSON.stringify(data, null, 2) }],
      structuredContent: data,
    };
  }
  return { content: [{ type: "text", text: markdown }] };
}

function pageSlice<T>(
  items: T[],
  offset: number,
  limit: number,
  format: ResponseFormat,
  total: number,
  build: (slice: T[], meta: { offset: number; has_more: boolean; next_offset?: number }) => JsonObject,
  renderPage: (slice: T[], meta: { offset: number; has_more: boolean; next_offset?: number }) => string,
): ToolResult {
  let count = Math.max(0, Math.min(limit, items.length - offset));
  if (offset >= items.length) count = 0;
  let slice = items.slice(offset, offset + count);
  let meta = { offset, has_more: offset + slice.length < total, ...(offset + slice.length < total ? { next_offset: offset + slice.length } : {}) };
  let data = build(slice, meta);
  let text = format === "json" ? JSON.stringify(data, null, 2) : renderPage(slice, meta);
  while (slice.length > 1 && text.length > CHARACTER_LIMIT) {
    count = Math.max(1, Math.floor(slice.length / 2));
    slice = items.slice(offset, offset + count);
    meta = { offset, has_more: offset + slice.length < total, ...(offset + slice.length < total ? { next_offset: offset + slice.length } : {}) };
    data = build(slice, meta);
    text = format === "json" ? JSON.stringify(data, null, 2) : renderPage(slice, meta);
  }
  if (format === "json") {
    return { content: [{ type: "text", text }], structuredContent: data };
  }
  return { content: [{ type: "text", text }] };
}

async function optionalJson(
  github: GitHubClient,
  path: string,
  ttlMs: number,
  signal?: AbortSignal,
): Promise<JsonObject | null> {
  try {
    const raw = await github.readJson<unknown>(path, ttlMs, signal);
    return isRecord(raw) ? raw : null;
  } catch (error) {
    if (error instanceof GitHubError && error.status === 404) return null;
    throw error;
  }
}

async function loadRegistry(
  github: GitHubClient,
  ttlMs: number,
  signal?: AbortSignal,
): Promise<{ version: number; bots: JsonObject[]; resolved: NormalizedBot[] }> {
  const raw = await github.readJson<unknown>(REPO_FILES.registry, ttlMs, signal);
  const doc = normalizeRegistryDoc(raw);
  const bots = doc.bots as JsonObject[];
  const resolved = bots.map((bot, i) => validateBotEntry(bot, i));
  return { version: doc.version, bots, resolved };
}

async function loadRegistryFresh(
  github: GitHubClient,
  signal?: AbortSignal,
): Promise<{ version: number; bots: JsonObject[]; resolved: NormalizedBot[]; sha: string; text: string }> {
  const file = await github.getFileForWrite(REPO_FILES.registry, signal);
  let parsed: unknown;
  try {
    parsed = JSON.parse(file.text);
  } catch {
    throw new GitHubError("data/bots.json is not valid JSON. Fix the file on GitHub before editing.");
  }
  const doc = normalizeRegistryDoc(parsed);
  const bots = doc.bots as JsonObject[];
  const resolved = bots.map((bot, i) => validateBotEntry(bot, i));
  return { version: doc.version, bots, resolved, sha: file.sha, text: file.text };
}

async function loadDashboard(
  github: GitHubClient,
  signal?: AbortSignal,
): Promise<JsonObject | null> {
  return optionalJson(github, REPO_FILES.dashboard, TTL.dynamic, signal);
}

function dashboardBotMap(dashboard: JsonObject | null): Map<string, JsonObject> {
  const out = new Map<string, JsonObject>();
  for (const item of asArray(dashboard?.bots)) {
    if (isRecord(item) && typeof item.id === "string") out.set(item.id, item);
  }
  return out;
}

function findBot(
  registry: { bots: JsonObject[]; resolved: NormalizedBot[] },
  botId: string,
): { raw: JsonObject; bot: NormalizedBot; index: number } {
  const index = registry.resolved.findIndex((b) => b.id === botId);
  if (index < 0) throw new ValidationError(botNotFoundMessage(botId, registry.bots));
  return { raw: registry.bots[index], bot: registry.resolved[index], index };
}

function botStateLabel(bot: NormalizedBot, dash: JsonObject | undefined, globalPaused: boolean): string {
  if (!bot.enabled) return "disabled";
  if (bot.paused || dash?.paused === true || globalPaused) return "paused";
  return "running";
}

function summarizePosition(value: unknown): string {
  if (!isRecord(value)) return String(value);
  const pair = asString(value.pair, "?");
  const side = asString(value.side, "long");
  const qty = numOrNull(value.qty);
  const entry = numOrNull(value.entry_price);
  const pnl = numOrNull(value.pnl);
  const bits = [`${side.toUpperCase()} ${qty ?? "?"} ${pair}`];
  if (entry !== null) bits.push(`entry ${entry}`);
  if (pnl !== null) bits.push(`PnL ${money(pnl)}`);
  return bits.join(", ");
}

function registerReadTools(server: McpServer, github: GitHubClient): void {
  server.registerTool(
    "paper_bot_list_bots",
    {
      title: "List paper bots",
      description:
        "List every bot with its equity, open position, last check time and state (running, paused or disabled). Reads data/bots.json and the dashboard. Use paper_bot_get_bot for one bot's full state.",
      inputSchema: z.strictObject({ response_format: ResponseFormatSchema }),
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    async ({ response_format }, ctx) =>
      runTool(async () => {
        const signal = ctx.mcpReq.signal;
        const [registry, dashboard] = await Promise.all([
          loadRegistry(github, TTL.registry, signal),
          loadDashboard(github, signal),
        ]);
        if (!dashboard) {
          throw new GitHubError("docs/data/dashboard.json was not found on main. Run a bot tick first.");
        }
        const globalPaused = dashboard.global_paused === true;
        const byId = dashboardBotMap(dashboard);
        const missingStateIds = registry.resolved.filter((b) => !byId.has(b.id)).map((b) => b.id);
        const stateById = new Map<string, JsonObject | null>();
        await Promise.all(
          missingStateIds.map(async (id) => {
            stateById.set(id, await optionalJson(github, REPO_FILES.botState(id), TTL.dynamic, signal));
          }),
        );

        const rows = registry.resolved.map((bot) => {
          const dash = byId.get(bot.id);
          const state = stateById.get(bot.id) ?? null;
          const stateObj = state ? asRecord(state) : {};
          const openPositions = dash ? asArray(dash.open_positions) : asArray(stateObj.positions && isRecord(stateObj.positions) ? Object.entries(stateObj.positions).map(([pair, p]) => ({ ...(isRecord(p) ? p : {}), pair })) : []);
          const lastCheck = dash ? (dash.last_check ?? null) : (stateObj.last_check ?? null);
          const lastCheckTime = isRecord(lastCheck) ? asString(lastCheck.time, "") || null : typeof lastCheck === "string" ? lastCheck : null;
          const equity = numOrNull(dash?.equity) ?? numOrNull(stateObj.equity) ?? bot.wallet;
          const stateLabel = botStateLabel(bot, dash, globalPaused);
          return {
            id: bot.id,
            name: bot.name,
            market: bot.market,
            symbols: bot.symbols,
            strategy: bot.strategy,
            profile: bot.profile,
            enabled: bot.enabled,
            paused: bot.paused || dash?.paused === true || globalPaused,
            state: stateLabel,
            equity,
            open_position_count: openPositions.length,
            open_positions: openPositions,
            last_check_time: lastCheckTime,
            last_check: lastCheck,
          };
        });

        const data: JsonObject = {
          generated_at: dashboard.generated_at ?? null,
          global_paused: globalPaused,
          count: rows.length,
          bots: rows,
        };
        const md = [
          `# Paper bots (${rows.length})`,
          `Global kill switch: ${globalPaused ? "ON (all bots paused)" : "off"}. Dashboard built: ${asString(dashboard.generated_at, "unknown")}.`,
          "",
          "| Bot | State | Equity | Open position | Last check |",
          "|---|---|---:|---|---|",
          ...rows.map((r) => {
            const pos = r.open_position_count
              ? r.open_positions.map(summarizePosition).join("; ")
              : "none";
            return `| ${r.name} (\`${r.id}\`) | ${r.state} | ${money(r.equity)} | ${pos} | ${r.last_check_time ?? "never"} |`;
          }),
          "",
          "Use `paper_bot_get_bot` with a bot id for full state, recent trades and settings.",
        ].join("\n");
        return render(data, md, response_format);
      }),
  );

  server.registerTool(
    "paper_bot_get_bot",
    {
      title: "Get one paper bot",
      description:
        "Get one bot by id: its full saved state, recent trades, the settings it runs (dashboard settings and data/bots.json config), equity and open positions. Use paper_bot_list_bots to find bot ids.",
      inputSchema: z.strictObject({
        bot_id: z.string().min(2).max(32).describe("Bot id from data/bots.json, e.g. 'crypto-xrp'"),
        trade_limit: z.number().int().min(1).max(100).default(20).describe("Number of recent trades to include"),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    async ({ bot_id, trade_limit, response_format }, ctx) =>
      runTool(async () => {
        const signal = ctx.mcpReq.signal;
        const registry = await loadRegistry(github, TTL.registry, signal);
        const { raw, bot } = findBot(registry, bot_id);
        const [state, dashboard] = await Promise.all([
          optionalJson(github, REPO_FILES.botState(bot_id), TTL.dynamic, signal),
          loadDashboard(github, signal),
        ]);
        const dash = dashboardBotMap(dashboard).get(bot_id);
        const stateObj = state ?? {};
        const globalPaused = dashboard?.global_paused === true;
        const stateLabel = botStateLabel(bot, dash, globalPaused);
        const allTrades = asArray(stateObj.trades);
        const recentTrades = allTrades.slice(-trade_limit).reverse().map((t) => (isRecord(t) ? { ...t, bot_id } : { bot_id, trade: t }));
        const runtimeSettings = isRecord(dash?.settings) ? dash.settings : {};
        const resolved = {
          id: bot.id,
          name: bot.name,
          market: bot.market,
          symbols: bot.symbols,
          data_source: bot.data_source,
          timeframe: bot.timeframe,
          enabled: bot.enabled,
          paused: bot.paused,
          wallet: bot.wallet,
          profile: bot.profile,
          strategy: bot.strategy,
          leverage: bot.leverage,
          leverage_max: bot.leverage_max,
          risk_mode: bot.risk_mode,
          risk_value: bot.risk_value,
          day_entry: bot.day_entry,
          day_exit: bot.day_exit,
          maker_entry: bot.maker_entry,
        };

        const data: JsonObject = {
          bot_id,
          name: bot.name,
          state: stateLabel,
          enabled: bot.enabled,
          paused: bot.paused || dash?.paused === true || globalPaused,
          equity: numOrNull(dash?.equity) ?? bot.wallet,
          open_positions: dash ? asArray(dash.open_positions) : asArray(Object.keys(asRecord(stateObj.positions))),
          last_check: dash?.last_check ?? stateObj.last_check ?? null,
          profile_label: dash?.profile_label ?? null,
          settings: runtimeSettings,
          config: raw,
          resolved_config: resolved,
          recent_trades: recentTrades,
          recent_trade_count: allTrades.length,
          full_state: state,
          state_note: state ? null : "No state file yet. The bot has not had a tick.",
        };

        const md = [
          `# ${bot.name} (\`${bot.id}\`)`,
          `- State: **${stateLabel}**${globalPaused ? " (global kill switch is ON)" : ""}`,
          `- Equity: ${money(data.equity)} | Open positions: ${asArray(data.open_positions).length}`,
          `- Last check: ${isRecord(data.last_check) ? asString(data.last_check.time, "unknown") : "never"}`,
          `- Profile: ${asString(dash?.profile_label, bot.profile)}`,
          "",
          `## Settings it runs`,
          "```json",
          JSON.stringify({ config: raw, resolved: resolved, runtime_settings: runtimeSettings }, null, 2),
          "```",
          "",
          `## Recent trades (${recentTrades.length} of ${allTrades.length})`,
          recentTrades.length
            ? recentTrades
                .map((t) => {
                  const tr = asRecord(t);
                  return `- ${asString(tr.exit_time, "?")} | ${asString(tr.pair, "?")} ${asString(tr.side, "long")} | ${asString(tr.exit_kind, "?")} | PnL ${money(tr.pnl)} | entry ${asString(String(tr.entry_price ?? "?"))} -> exit ${asString(String(tr.exit_price ?? "?"))}`;
                })
                .join("\n")
            : "No closed trades yet.",
          "",
          "## Full state",
          "```json",
          JSON.stringify(state, null, 2),
          "```",
        ].join("\n");
        return render(data, md, response_format);
      }),
  );

  server.registerTool(
    "paper_bot_get_scorecard",
    {
      title: "Get bot scorecards",
      description:
        "Read the scorecard for every bot or one bot: grade (strong, ok, weak, failing), return after fees and slippage, profit factor, win rate, trade count and trades per week, max drawdown, fees and slippage as a share of starting money, days without a closed trade, one-line grade reason, fixed thresholds and the recent auto-pause log. Read-only; reads docs/data/dashboard.json.",
      inputSchema: z.strictObject({
        bot_id: z.string().min(2).max(32).optional().describe("Optional bot id from data/bots.json; leave out for every bot"),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    async ({ bot_id, response_format }, ctx) =>
      runTool(async () => {
        const dashboard = await loadDashboard(github, ctx.mcpReq.signal);
        if (!dashboard) {
          throw new GitHubError("docs/data/dashboard.json was not found on main. Run a bot tick first.");
        }
        const all = asArray(dashboard.scorecards).filter(isRecord);
        let rows = all;
        if (bot_id) {
          rows = all.filter((item) => item.id === bot_id);
          if (!rows.length) {
            const ids = all.map((item) => asString(item.id)).filter(Boolean);
            throw new ValidationError(
              `Unknown bot id '${bot_id}'. Available bot ids: ${ids.join(", ") || "(none)"}. Call paper_bot_list_bots to see them.`,
            );
          }
        }
        const thresholds = isRecord(dashboard.scorecard_rules) ? dashboard.scorecard_rules : {};
        const autoPauses = asArray(dashboard.auto_pauses).filter(isRecord);
        const data: JsonObject = {
          generated_at: dashboard.generated_at ?? null,
          thresholds,
          count: rows.length,
          scorecards: rows,
          auto_pauses: autoPauses,
        };
        const md = [
          `# Bot scorecards (${rows.length})`,
          `Worst first: failing, weak, ok, strong. Dashboard built: ${asString(dashboard.generated_at, "unknown")}.`,
          "",
          "| Grade | Bot | Return | Profit factor | Win rate | Trades | Trades/week | Max drawdown | Fees | Slippage | Days no trade |",
          "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
          ...rows.map((s) => {
            const wins = numOrNull(s.win_rate_pct);
            const pf = s.profit_factor_display;
            return `| ${asString(s.grade_label, asString(s.grade, "?"))} | ${asString(s.name, "")} (\`${asString(s.id, "?")}\`) | ${pct(s.return_pct)} | ${pf === "inf" ? "inf" : pf === "n/a" || pf == null ? "n/a" : Number(pf).toFixed(2)} | ${wins === null ? "n/a" : `${wins.toFixed(1)}%`} | ${String(s.trades ?? 0)} | ${String(s.trades_per_week ?? 0)} | ${Number(s.max_drawdown_pct ?? 0).toFixed(2)}% | ${pct(s.fees_pct_of_start)} | ${pct(s.slippage_pct_of_start)} | ${String(s.days_without_trade ?? 0)} |`;
          }),
          "",
          ...rows.map((s) => `- **${asString(s.name, "")}**: ${asString(s.reason, "")}`),
          "",
          "## Auto-pause log (recent)",
          autoPauses.length
            ? autoPauses.map((p) => `- ${asString(p.time, "?")} | ${asString(p.bot, "?")} | ${asString(p.rule, "?")} | ${asString(p.reason, "")} | ${JSON.stringify(p.numbers ?? {})}`).join("\n")
            : "No automatic pauses recorded.",
        ].join("\n");
        return render(data, md, response_format);
      }),
  );

  server.registerTool(
    "paper_bot_list_trades",
    {
      title: "List recent trades",
      description:
        "List recent closed trades across all bots, newest first, with paging (limit and offset). Reads each bot's saved state. Use paper_bot_get_bot to see one bot's full state.",
      inputSchema: z.strictObject({
        limit: z.number().int().min(1).max(100).default(20).describe("Trades to return (1-100)"),
        offset: z.number().int().min(0).default(0).describe("Number of trades to skip for paging"),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    async ({ limit, offset, response_format }, ctx) =>
      runTool(async () => {
        const signal = ctx.mcpReq.signal;
        const registry = await loadRegistry(github, TTL.registry, signal);
        const all: JsonObject[] = [];
        let botsWithoutState = 0;
        await Promise.all(
          registry.resolved.map(async (bot) => {
            const state = await optionalJson(github, REPO_FILES.botState(bot.id), TTL.dynamic, signal);
            if (!state) {
              botsWithoutState += 1;
              return;
            }
            for (const t of asArray(state.trades)) {
              if (isRecord(t)) all.push({ ...t, bot_id: bot.id, bot_name: bot.name });
            }
          }),
        );
        all.sort((a, b) => {
          const at = asString(a.exit_time);
          const bt = asString(b.exit_time);
          if (at !== bt) return at < bt ? 1 : -1;
          return asString(a.id).localeCompare(asString(b.id));
        });
        const total = all.length;
        return pageSlice(
          all,
          offset,
          limit,
          response_format,
          total,
          (slice, meta) => ({
            total,
            count: slice.length,
            offset: meta.offset,
            has_more: meta.has_more,
            ...(meta.next_offset !== undefined ? { next_offset: meta.next_offset } : {}),
            bots_checked: registry.resolved.length,
            bots_without_state: botsWithoutState,
            trades: slice,
          }),
          (slice, meta) => {
            const lines = [
              `# Recent closed trades (${slice.length} of ${total})`,
              `Showing from offset ${meta.offset}. Bots checked: ${registry.resolved.length}.`,
              "",
            ];
            if (!slice.length) lines.push("No closed trades in this page.");
            for (const t of slice) {
              lines.push(
                `- ${asString(t.exit_time, "?")} | ${asString(t.bot_name, asString(t.bot_id, "?"))} | ${asString(t.pair, "?")} ${asString(t.side, "long")} | ${asString(t.exit_kind, "?")} | PnL ${money(t.pnl)} | fees ${money(t.fees)}`,
              );
            }
            if (meta.has_more) lines.push("", `More trades: call again with offset=${meta.next_offset}.`);
            return lines.join("\n");
          },
        );
      }),
  );

  server.registerTool(
    "paper_bot_get_news",
    {
      title: "Get news for a bot",
      description:
        "Get the stored news headlines for one bot, plus its latest AI note (if any). News never changes a trade. Supports paging with limit and offset. Use paper_bot_list_bots for bot ids.",
      inputSchema: z.strictObject({
        bot_id: z.string().min(2).max(32).describe("Bot id from data/bots.json"),
        limit: z.number().int().min(1).max(50).default(20).describe("News items to return (1-50)"),
        offset: z.number().int().min(0).default(0).describe("Number of items to skip for paging"),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    async ({ bot_id, limit, offset, response_format }, ctx) =>
      runTool(async () => {
        const signal = ctx.mcpReq.signal;
        const registry = await loadRegistry(github, TTL.registry, signal);
        findBot(registry, bot_id);
        const [news, dashboard] = await Promise.all([
          optionalJson(github, REPO_FILES.botNews(bot_id), TTL.news, signal),
          loadDashboard(github, signal),
        ]);
        if (!news) {
          throw new GitHubError(
            `No news file for bot '${bot_id}' yet (${REPO_FILES.botNews(bot_id)}). Run a tick first.`,
          );
        }
        const items = asArray(news.items);
        const total = items.length;
        const dash = dashboardBotMap(dashboard).get(bot_id);
        const ai = { ...asRecord(dash?.ai), ...asRecord(news.ai) };
        return pageSlice(
          items,
          offset,
          limit,
          response_format,
          total,
          (slice, meta) => ({
            bot_id,
            updated_at: news.updated_at ?? null,
            last_fetch_ts: news.last_fetch_ts ?? null,
            ai,
            total,
            count: slice.length,
            offset: meta.offset,
            has_more: meta.has_more,
            ...(meta.next_offset !== undefined ? { next_offset: meta.next_offset } : {}),
            items: slice,
          }),
          (slice, meta) => {
            const lines = [
              `# News for bot \`${bot_id}\``,
              `Updated: ${asString(news.updated_at, "unknown")} | Showing ${slice.length} of ${total}.`,
            ];
            if (ai.note) lines.push("", `AI note: ${asString(ai.note)}`);
            lines.push("");
            if (!slice.length) lines.push("No news items in this page.");
            for (const rawItem of slice) {
              const item = asRecord(rawItem);
              const title = asString(item.title, "(no title)");
              const link = asString(item.link);
              lines.push(
                `- ${title} — ${asString(item.source, "unknown source")} (${asString(item.published, "date unknown")}, matched ${asString(item.matched, "?")})${link ? ` ${link}` : ""}`,
              );
            }
            if (meta.has_more) lines.push("", `More news: call again with offset=${meta.next_offset}.`);
            return lines.join("\n");
          },
        );
      }),
  );

  server.registerTool(
    "paper_bot_get_latest_research",
    {
      title: "Get latest research run",
      description:
        "Get the latest strategy research run summary (what was tested: rule, settings bounds, blocks, median results, proposal and sealed result) and the leaderboard rows sorted by fitness. Rows not promoted are marked rejected. Optional run_id picks an older run. Supports paging of leaderboard rows.",
      inputSchema: z.strictObject({
        run_id: z
          .string()
          .regex(/^[A-Za-z0-9._-]{1,120}$/)
          .optional()
          .describe("Optional run id, e.g. 'carry-crypto-20261230-1'. Default: latest run by created_at, then run_id."),
        limit: z.number().int().min(1).max(100).default(20).describe("Leaderboard rows to return (1-100)"),
        offset: z.number().int().min(0).default(0).describe("Leaderboard rows to skip for paging"),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    async ({ run_id, limit, offset, response_format }, ctx) =>
      runTool(async () => {
        const signal = ctx.mcpReq.signal;
        const index = await github.readJson<unknown>(REPO_FILES.researchIndex, TTL.researchIndex, signal);
        const researchRows = asArray(asRecord(index).research).filter(isRecord);
        if (!researchRows.length) {
          throw new GitHubError("No research runs found in docs/data/backtest/index.json. Run the research-loop workflow first.");
        }
        const sorted = [...researchRows].sort((a, b) => {
          const ac = asString(a.created_at);
          const bc = asString(b.created_at);
          if (ac !== bc) return ac < bc ? -1 : 1;
          return asString(a.run_id).localeCompare(asString(b.run_id));
        });
        let row: JsonObject | undefined;
        if (run_id) {
          row = sorted.find((r) => r.run_id === run_id);
          if (!row) {
            const ids = sorted.map((r) => asString(r.run_id)).filter(Boolean).join(", ");
            throw new ValidationError(`No research run '${run_id}'. Available runs: ${ids}.`);
          }
        } else {
          row = sorted[sorted.length - 1];
        }
        const chosenId = asString(row?.run_id);
        const run = await github.readJson<unknown>(`${REPO_FILES.researchDir}/${chosenId}.json`, TTL.researchRun, signal);
        const runObj = asRecord(run);
        if (runObj.format !== "research-1") {
          throw new GitHubError(`Research run file for '${chosenId}' is not format research-1.`);
        }
        const proposal = isRecord(runObj.proposal) ? runObj.proposal : null;
        const sealed = isRecord(runObj.sealed) ? runObj.sealed : null;
        const proposalId = proposal && typeof proposal.id === "string" ? proposal.id : null;
        const sealedPassed = Boolean(sealed && sealed.beats_fees === true && sealed.beats_hold === true);
        let verdict: string;
        if (!proposal) {
          verdict = `REJECT — no proposal${runObj.spike_reason ? `: ${asString(runObj.spike_reason)}` : ""}`;
        } else if (!sealed) {
          verdict = "PROPOSAL ONLY — sealed block not opened; not live. Any promotion is a manual edit.";
        } else if (sealedPassed) {
          verdict = "PROPOSAL ONLY — sealed block passed; not live. Any promotion is a manual edit.";
        } else {
          verdict = "REJECT — sealed block failed (made no money or did not beat holding). Do not promote.";
        }

        const variants = asArray(runObj.variants).filter(isRecord);
        const scored = variants.map((v) => {
          const fitRaw = v.fitness;
          const fitness = typeof fitRaw === "number" ? fitRaw : numOrNull(asRecord(fitRaw).score);
          return { v, fitness };
        });
        scored.sort((a, b) => (b.fitness ?? Number.NEGATIVE_INFINITY) - (a.fitness ?? Number.NEGATIVE_INFINITY));
        const leaderboard = scored.map(({ v, fitness }, i) => {
          const tune = asRecord(v.tune);
          const prove = asRecord(v.prove);
          const isChosen = proposalId !== null && v.id === proposalId;
          const rowVerdict = isChosen && sealedPassed
            ? "proposal only (not live)"
            : isChosen
              ? "rejected (sealed block failed)"
              : "rejected (not proposed)";
          return {
            rank: i + 1,
            variant_id: v.id ?? null,
            generation: v.generation ?? null,
            params: v.params ?? null,
            fitness_pct: fitness,
            tune_pct: numOrNull(tune.score),
            prove_pct: numOrNull(prove.score),
            tune_drawdown_pct: numOrNull(tune.dd),
            prove_drawdown_pct: numOrNull(prove.dd),
            tune_trades: numOrNull(tune.trades),
            prove_trades: numOrNull(prove.trades),
            chosen: isChosen,
            rejected: !(isChosen && sealedPassed),
            status: rowVerdict,
          };
        });

        const summary = {
          run_id: runObj.run_id ?? chosenId,
          created_at: runObj.created_at ?? row?.created_at ?? null,
          rule: runObj.rule ?? row?.rule ?? null,
          rule_label: runObj.rule_label ?? row?.rule_label ?? null,
          market: runObj.market ?? row?.market ?? null,
          timeframe: runObj.timeframe ?? row?.timeframe ?? null,
          symbols: runObj.symbols ?? row?.symbols ?? [],
          variants_tried: runObj.variants_tried ?? row?.variants_tried ?? variants.length,
          population_per_generation: runObj.population_per_generation ?? null,
          generations_run: runObj.generations_run ?? row?.generations_run ?? null,
          stop_reason: runObj.stop_reason ?? null,
          blocks: runObj.blocks ?? null,
          data: runObj.data ?? null,
          cost_model: runObj.cost_model ?? null,
          bounds: runObj.bounds ?? null,
          summary: runObj.summary ?? null,
          holds: runObj.holds ?? null,
          spike: runObj.spike ?? false,
          spike_reason: runObj.spike_reason ?? null,
          proposal,
          proposal_file: runObj.proposal_file ?? null,
          sealed,
          verdict,
          report: row?.report ?? `data/research/${chosenId}.md`,
          latest_rule: !run_id ? "Selected as latest by created_at, then run_id." : null,
        };
        const total = leaderboard.length;
        return pageSlice(
          leaderboard,
          offset,
          limit,
          response_format,
          total,
          (slice, meta) => ({
            summary,
            leaderboard: {
              total,
              count: slice.length,
              offset: meta.offset,
              has_more: meta.has_more,
              ...(meta.next_offset !== undefined ? { next_offset: meta.next_offset } : {}),
              rows: slice,
            },
          }),
          (slice, meta) => {
            const s = asRecord(summary.summary);
            const distRow = (label: string, key: string): string => {
              const d = asRecord(s[key]);
              const share = numOrNull(d.beat_fees_share);
              return `| ${label} | ${pct(d.median)} | ${pct(d.p10)} | ${pct(d.p90)} | ${share === null ? "n/a" : `${(share * 100).toFixed(1)}%`} | ${pct(d.worst_drawdown)} |`;
            };
            const lines = [
              `# Latest research run: ${asString(summary.run_id)}`,
              `- Created: ${asString(summary.created_at, "unknown")} | Rule: ${asString(summary.rule_label, asString(summary.rule))} | Market: ${asString(summary.market)} | Timeframe: ${asString(summary.timeframe, "n/a")}`,
              `- Variants tried: ${String(summary.variants_tried)} | Generations: ${String(summary.generations_run ?? "n/a")} | Stop: ${asString(summary.stop_reason, "n/a")}`,
              `- Symbols: ${asArray(summary.symbols).join(", ") || "n/a"}`,
              `- Verdict: **${summary.verdict}**`,
              "",
              "## Distribution (return after fees)",
              "| View | Median | 10th pct | 90th pct | Beat fees | Worst drawdown |",
              "|---|---:|---:|---:|---:|---:|",
              distRow("Tune", "tune"),
              distRow("Prove", "prove"),
              distRow("Fitness = min(tune, prove)", "fitness"),
              "",
              "## Proposal and sealed block",
              proposal
                ? `- Proposal: \`${asString(proposal.id)}\` — ${asString(proposal.settings_text, JSON.stringify(proposal.settings ?? {}))}; fitness ${pct(proposal.score)}, tune ${pct(proposal.tune)}, prove ${pct(proposal.prove)}`
                : "- Proposal: none.",
              sealed
                ? `- Sealed: opened ${asString(sealed.opened_at)}; return ${pct(sealed.score)}, hold ${pct(sealed.hold_median)}, drawdown ${pct(sealed.dd)}; beats fees: ${sealed.beats_fees === true ? "yes" : "no"}, beats hold: ${sealed.beats_hold === true ? "yes" : "no"}; variants tried beside it: ${String(sealed.variants_tried ?? "?")}`
                : "- Sealed: not opened. The search never reads the sealed block.",
              runObj.spike_reason ? `- Why no proposal / spike note: ${asString(runObj.spike_reason)}` : "",
              "",
              `## Leaderboard (${slice.length} of ${total}, sorted by fitness)`,
              "| Rank | Variant | Fitness | Tune | Prove | Status |",
              "|---:|---|---:|---:|---:|---|",
              ...slice.map((rowData) => {
                const r = rowData as JsonObject;
                return `| ${String(r.rank)} | \`${asString(r.variant_id)}\` | ${pct(r.fitness_pct)} | ${pct(r.tune_pct)} | ${pct(r.prove_pct)} | ${asString(r.status)} |`;
              }),
            ].filter((line) => line !== "");
            if (meta.has_more) lines.push("", `More rows: call again with offset=${meta.next_offset}.`);
            return lines.join("\n");
          },
        );
      }),
  );
}

function dispatchPayload(
  repo: string,
  branch: string,
  workflow: string,
  inputs: Record<string, string>,
): JsonObject {
  return {
    workflow,
    ref: branch,
    inputs,
    run_url: `https://github.com/${repo}/actions/workflows/${workflow}`,
    dispatched: true,
  };
}

function registerActTools(server: McpServer, github: GitHubClient, repo: string): void {
  server.registerTool(
    "paper_bot_tick_now",
    {
      title: "Tick paper bots now",
      description:
        "Ask GitHub Actions to run the paper-bot workflow now with mode=run. Every dispatch runs the full check; the force input is kept for older callers and has no effect. No fee, risk, leverage or strategy setting changes. Use paper_bot_pause_bot or paper_bot_resume_bot for one bot.",
      inputSchema: z.strictObject({
        force: z.boolean().default(true).describe("Kept for compatibility; every dispatch runs a full tick now (default true)"),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
    },
    async ({ force, response_format }, ctx) =>
      runTool(async () => {
        const inputs: Record<string, string> = { mode: "run", force: force ? "true" : "false" };
        const sent = await github.dispatchWorkflow(BOT_WORKFLOW, inputs, ctx.mcpReq.signal);
        const data: JsonObject = { action: "tick_now", ...dispatchPayload(repo, sent.ref, sent.workflow, sent.inputs) };
        const md = [
          "Tick requested: the paper-bot workflow was dispatched with `mode=run`.",
          `- Workflow: \`${sent.workflow}\` on \`${sent.ref}\``,
          `- Inputs sent: \`${JSON.stringify(sent.inputs)}\``,
          `- Runs: ${asString(data.run_url)}`,
          "A new run appears in the GitHub Actions tab. The workflow may still queue behind another tick.",
        ].join("\n");
        return render(data, md, response_format);
      }),
  );

  server.registerTool(
    "paper_bot_pause_bot",
    {
      title: "Pause one paper bot",
      description:
        "Pause ONE bot by id: dispatches the paper-bot workflow with mode=pause and that bot id. Returns the bot id and the inputs sent. Pausing does not close an open position; it freezes that bot. Use paper_bot_resume_bot to start it again.",
      inputSchema: z.strictObject({
        bot_id: z.string().min(2).max(32).describe("Bot id from data/bots.json"),
        reason: z
          .string()
          .max(200)
          .default("Paused by owner from MCP server")
          .describe("Short pause reason shown on the dashboard"),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    async ({ bot_id, reason, response_format }, ctx) =>
      runTool(async () => {
        const registry = await loadRegistry(github, TTL.registry, ctx.mcpReq.signal);
        findBot(registry, bot_id);
        const inputs: Record<string, string> = { mode: "pause", bot: bot_id, reason };
        const sent = await github.dispatchWorkflow(BOT_WORKFLOW, inputs, ctx.mcpReq.signal);
        const data: JsonObject = {
          action: "pause",
          bot_id,
          ...dispatchPayload(repo, sent.ref, sent.workflow, sent.inputs),
          note: "Pausing does not close an open position. Exits resume when the bot is resumed.",
        };
        const md = [
          `Pause requested for bot \`${bot_id}\`.`,
          `- Workflow: \`${sent.workflow}\` on \`${sent.ref}\``,
          `- Bot id sent: \`${bot_id}\``,
          `- Inputs sent: \`${JSON.stringify(sent.inputs)}\``,
          `- Runs: ${asString(data.run_url)}`,
          "Pausing does not close an open position.",
        ].join("\n");
        return render(data, md, response_format);
      }),
  );

  server.registerTool(
    "paper_bot_resume_bot",
    {
      title: "Resume one paper bot",
      description:
        "Resume ONE paused bot by id: dispatches the paper-bot workflow with mode=resume and that bot id. Returns the bot id and the inputs sent. Use paper_bot_pause_bot to pause it.",
      inputSchema: z.strictObject({
        bot_id: z.string().min(2).max(32).describe("Bot id from data/bots.json"),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: true },
    },
    async ({ bot_id, response_format }, ctx) =>
      runTool(async () => {
        const registry = await loadRegistry(github, TTL.registry, ctx.mcpReq.signal);
        findBot(registry, bot_id);
        const inputs: Record<string, string> = { mode: "resume", bot: bot_id };
        const sent = await github.dispatchWorkflow(BOT_WORKFLOW, inputs, ctx.mcpReq.signal);
        const data: JsonObject = { action: "resume", bot_id, ...dispatchPayload(repo, sent.ref, sent.workflow, sent.inputs) };
        const md = [
          `Resume requested for bot \`${bot_id}\`.`,
          `- Workflow: \`${sent.workflow}\` on \`${sent.ref}\``,
          `- Bot id sent: \`${bot_id}\``,
          `- Inputs sent: \`${JSON.stringify(sent.inputs)}\``,
          `- Runs: ${asString(data.run_url)}`,
        ].join("\n");
        return render(data, md, response_format);
      }),
  );

  server.registerTool(
    "paper_bot_add_bot",
    {
      title: "Add a paper bot",
      description:
        "Add one bot to data/bots.json through the GitHub API, validated against the existing schema. Refuses unknown fields and invalid combinations (market, symbol, data_source, timeframe, profile, leverage and risk rules). Never changes fees or existing bots. Requires Contents write on the repo.",
      inputSchema: z.strictObject({
        bot: BotInputSchema.describe("New bot. Required fields: id, market, symbol, data_source. Other fields take their schema defaults."),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
    },
    async ({ bot, response_format }, ctx) =>
      runTool(async () => {
        assertKnownBotFields(bot, "bot");
        const validated = validateBotEntry(bot, 0);
        // Validate all fields before spending a GitHub write request.
        const entry = serializeBot(validated);
        const fresh = await loadRegistryFresh(github, ctx.mcpReq.signal);
        if (fresh.resolved.some((b) => b.id === validated.id)) {
          throw new ValidationError(
            `A bot with id '${validated.id}' already exists. Use paper_bot_edit_bot to change it, or pick a new id.`,
          );
        }
        const doc = { version: fresh.version || 1, bots: [...fresh.bots, entry] };
        const text = `${JSON.stringify(doc, null, 2)}\n`;
        const write = await github.putFile(
          REPO_FILES.registry,
          text,
          fresh.sha,
          `bot: add ${validated.id} via MCP`,
          ctx.mcpReq.signal,
        );
        const data = {
          action: "add",
          bot_id: validated.id,
          bot: entry,
          commit_sha: write.commit_sha,
          file_sha: write.sha,
        };
        const md = [
          `Added bot \`${validated.id}\` to \`data/bots.json\`.`,
          "```json",
          JSON.stringify(entry, null, 2),
          "```",
          "The next tick starts its own folder under `data/bots/`. No fee, risk, leverage ceiling or existing bot was changed.",
        ].join("\n");
        return render(data, md, response_format);
      }),
  );

  server.registerTool(
    "paper_bot_edit_bot",
    {
      title: "Edit a paper bot",
      description:
        "Edit one bot in data/bots.json through the GitHub API. Send only the fields to change; unknown fields are refused. Changing risk rules or leverage needs confirm_risk_change=true; changing the leverage ceiling needs confirm_leverage_ceiling_change=true; changing the live strategy (strategy, profile, timeframe, symbol, market, data_source, day entry/exit, maker entry) needs confirm_strategy_change=true. duration_days and loss_cap_usd can be changed without a confirmation flag; loss_cap_usd is a dollar amount and null removes the cap, duration_days is days and null removes the limit. Set restart_token to a new value to restart the bot (fresh loss cap and duration). A change that raises leverage above the bot's current ceiling is refused unless the ceiling is also raised with the explicit flag. Fees cannot be set at all.",
      inputSchema: z.strictObject({
        bot_id: z.string().min(2).max(32).describe("Bot id to edit. The id itself cannot be changed."),
        changes: z.looseObject({}).describe("Object with only the bot fields to change. Allowed fields: " + ALLOWED_BOT_FIELDS.join(", ")),
        confirm_risk_change: z.boolean().default(false).describe("Explicitly allow changes to risk_mode, risk_value or leverage"),
        confirm_leverage_ceiling_change: z.boolean().default(false).describe("Explicitly allow a change to leverage_max"),
        confirm_strategy_change: z.boolean().default(false).describe("Explicitly allow changes to strategy, profile, timeframe, symbol, market, data_source, day_entry, day_exit or maker_entry"),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: false, destructiveHint: true, idempotentHint: false, openWorldHint: true },
    },
    async (
      { bot_id, changes, confirm_risk_change, confirm_leverage_ceiling_change, confirm_strategy_change, response_format },
      ctx,
    ) =>
      runTool(async () => {
        if (!isRecord(changes) || Object.keys(changes).length === 0) {
          throw new ValidationError("changes must be a non-empty object with the fields to edit.");
        }
        assertKnownBotFields(changes, "changes");
        if (changes.id !== undefined && changes.id !== bot_id) {
          throw new ValidationError(
            `The bot id cannot be changed (got '${String(changes.id)}' for bot '${bot_id}'). Add a new bot instead.`,
          );
        }
        const fresh = await loadRegistryFresh(github, ctx.mcpReq.signal);
        const { raw, bot, index } = findBot(fresh, bot_id);
        const existing = bot;

        // Explicit confirmations for risk, leverage ceiling and live strategy changes.
        const sameNumber = (a: unknown, b: number): boolean => {
          if (typeof a === "number" && Number.isFinite(a)) return a === b;
          if (typeof a === "string" && a.trim() !== "") return Number(a) === b;
          return false;
        };
        const sameSymbols = (value: unknown): boolean => {
          const list = typeof value === "string" ? [value] : Array.isArray(value) ? value : null;
          if (!list || list.length !== existing.symbols.length) return false;
          return list.every((s, i) => s === existing.symbols[i]);
        };
        const changed = (key: string): boolean => {
          if (!(key in changes)) return false;
          const val = changes[key];
          switch (key) {
            case "risk_mode": return val !== existing.risk_mode;
            case "risk_value": return !sameNumber(val, existing.risk_value);
            case "leverage": return !sameNumber(val, existing.leverage);
            case "leverage_max": return !sameNumber(val, existing.leverage_max);
            case "strategy": return val !== existing.strategy;
            case "profile": return val !== existing.profile;
            case "timeframe": return val !== existing.timeframe;
            case "day_entry": return val !== existing.day_entry;
            case "day_exit": return val !== existing.day_exit;
            case "maker_entry": return val !== existing.maker_entry;
            case "market": return val !== existing.market;
            case "data_source": return val !== existing.data_source;
            case "symbol": return !sameSymbols(val);
            default: return JSON.stringify(val) !== JSON.stringify(raw[key]);
          }
        };

        // A leverage raise above the current ceiling is refused unless the ceiling is explicitly raised too.
        // Checked first so the caller always gets the ceiling error, even without a confirmation flag.
        if (changes.leverage !== undefined) {
          const rawLev = changes.leverage;
          const newLev = typeof rawLev === "number" ? rawLev : typeof rawLev === "string" && rawLev.trim() !== "" ? Number(rawLev) : NaN;
          if (Number.isFinite(newLev) && newLev > existing.leverage_max) {
            const ceilingRaised = changed("leverage_max") && confirm_leverage_ceiling_change;
            if (!ceilingRaised) {
              throw new ValidationError(
                `Refused: leverage ${newLev} is above this bot's current ceiling of ${existing.leverage_max}. Keep leverage at or below ${existing.leverage_max}, or raise leverage_max with confirm_leverage_ceiling_change=true. No change was made.`,
              );
            }
          }
        }
        if ((changed("risk_mode") || changed("risk_value") || changed("leverage")) && !confirm_risk_change) {
          throw new ValidationError(
            "This edit changes risk rules or leverage. Send confirm_risk_change=true to allow it. No change was made.",
          );
        }
        if (changed("leverage_max") && !confirm_leverage_ceiling_change) {
          throw new ValidationError(
            "This edit changes the bot's leverage ceiling (leverage_max). Send confirm_leverage_ceiling_change=true to allow it. No change was made.",
          );
        }
        const strategyKeys = ["strategy", "profile", "timeframe", "day_entry", "day_exit", "maker_entry", "slippage_mode", "symbol", "market", "data_source"];
        if (strategyKeys.some((k) => changed(k)) && !confirm_strategy_change) {
          throw new ValidationError(
            `This edit changes the live strategy (${strategyKeys.filter((k) => changed(k)).join(", ")}). Send confirm_strategy_change=true to allow it. No change was made.`,
          );
        }

        const merged: JsonObject = { ...raw, ...changes };
        // Switching a bot on starts a fresh loss cap and duration.
        if (merged.enabled === true && raw.enabled === false && changes.restart_token === undefined) {
          merged.restart_token = new Date().toISOString();
        }
        const validated = validateBotEntry(merged, index);
        const entry = serializeBot(validated);

        const changedFields: string[] = [];
        const compareKeys: Array<[string, unknown, unknown]> = [
          ["name", existing.name, validated.name],
          ["market", existing.market, validated.market],
          ["symbol", existing.symbols, validated.symbols],
          ["data_source", existing.data_source, validated.data_source],
          ["source_symbol", raw.source_symbol ?? undefined, validated.source_symbol],
          ["timeframe", existing.timeframe, validated.timeframe],
          ["enabled", existing.enabled, validated.enabled],
          ["paused", existing.paused, validated.paused],
          ["wallet", existing.wallet, validated.wallet],
          ["profile", existing.profile, validated.profile],
          ["strategy", existing.strategy, validated.strategy],
          ["leverage", existing.leverage, validated.leverage],
          ["leverage_max", existing.leverage_max, validated.leverage_max],
          ["risk_mode", existing.risk_mode, validated.risk_mode],
          ["risk_value", existing.risk_value, validated.risk_value],
          ["day_entry", existing.day_entry, validated.day_entry],
          ["day_exit", existing.day_exit, validated.day_exit],
          ["maker_entry", existing.maker_entry, validated.maker_entry],
          ["duration_days", existing.duration_days, validated.duration_days],
          ["loss_cap_usd", existing.loss_cap_usd, validated.loss_cap_usd],
          ["restart_token", existing.restart_token, validated.restart_token],
          ["note", existing.note, validated.note],
        ];
        for (const [key, before, after] of compareKeys) {
          if (JSON.stringify(before) !== JSON.stringify(after)) changedFields.push(key);
        }
        const doc = { version: fresh.version || 1, bots: fresh.bots.map((b, i) => (i === index ? entry : b)) };
        const text = `${JSON.stringify(doc, null, 2)}\n`;
        const write = await github.putFile(
          REPO_FILES.registry,
          text,
          fresh.sha,
          `bot: edit ${bot_id} via MCP`,
          ctx.mcpReq.signal,
        );
        const data = {
          action: "edit",
          bot_id,
          changed_fields: changedFields,
          bot: entry,
          commit_sha: write.commit_sha,
          file_sha: write.sha,
        };
        const md = [
          `Edited bot \`${bot_id}\` in \`data/bots.json\`.`,
          `Changed fields: ${changedFields.length ? changedFields.map((f) => `\`${f}\``).join(", ") : "(none — the values matched)"}`,
          "```json",
          JSON.stringify(entry, null, 2),
          "```",
        ].join("\n");
        return render(data, md, response_format);
      }),
  );

  server.registerTool(
    "paper_bot_delete_bot",
    {
      title: "Delete a paper bot",
      description:
        "Delete one bot through the GitHub API. First archives its files (data/bots/<id>/state.json, log.jsonl, news.json and open_positions.json for any open trade) to data/deleted/<id>-<timestamp>/, then removes the bot from data/bots.json and deletes the original files. The bot then disappears from paper_bot_list_bots and the dashboard. The last bot cannot be deleted. Requires Contents write on the repo.",
      inputSchema: z.strictObject({
        bot_id: z.string().min(2).max(32).describe("Bot id to delete."),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: false, destructiveHint: true, idempotentHint: false, openWorldHint: true },
    },
    async ({ bot_id, response_format }, ctx) =>
      runTool(async () => {
        const fresh = await loadRegistryFresh(github, ctx.mcpReq.signal);
        const { index } = findBot(fresh, bot_id);
        if (fresh.bots.length <= 1) {
          throw new ValidationError("Cannot delete the last bot: data/bots.json must keep at least one bot. No change was made.");
        }
        const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
        const archivePath = `data/deleted/${bot_id}-${stamp}`;
        const botDir = `data/bots/${bot_id}`;
        const entries = await github.listDirectoryFresh(botDir, ctx.mcpReq.signal);
        const files = entries.filter((e) => e.type === "file");
        const archivedFiles: string[] = [];
        let openPositions: unknown[] = [];
        for (const f of files) {
          const got = await github.getFileForWrite(`${botDir}/${f.name}`, ctx.mcpReq.signal);
          if (f.name === "state.json") {
            try {
              const st = JSON.parse(got.text) as Record<string, unknown>;
              const positions = isRecord(st.positions) ? st.positions : {};
              openPositions = Object.entries(positions).map(([pair, pos]) =>
                isRecord(pos) ? { ...pos, pair } : { pair, position: pos },
              );
            } catch {
              openPositions = [];
            }
          }
          await github.putFile(
            `${archivePath}/${f.name}`,
            got.text,
            undefined,
            `bot: archive ${bot_id} ${f.name} before delete via MCP`,
            ctx.mcpReq.signal,
          );
          archivedFiles.push(f.name);
        }
        await github.putFile(
          `${archivePath}/open_positions.json`,
          `${JSON.stringify(openPositions, null, 2)}\n`,
          undefined,
          `bot: archive open trades for ${bot_id} via MCP`,
          ctx.mcpReq.signal,
        );
        archivedFiles.push("open_positions.json");
        await github.putFile(
          `${archivePath}/deleted.json`,
          `${JSON.stringify({ bot_id, deleted_at: stamp, archived_files: archivedFiles, removed_from_registry: true }, null, 2)}\n`,
          undefined,
          `bot: archive delete note for ${bot_id} via MCP`,
          ctx.mcpReq.signal,
        );
        archivedFiles.push("deleted.json");
        const doc = { version: fresh.version || 1, bots: fresh.bots.filter((_, i) => i !== index) };
        const write = await github.putFile(
          REPO_FILES.registry,
          `${JSON.stringify(doc, null, 2)}\n`,
          fresh.sha,
          `bot: delete ${bot_id} via MCP`,
          ctx.mcpReq.signal,
        );
        for (const f of files) {
          try {
            await github.deleteFile(`${botDir}/${f.name}`, f.sha, `bot: remove ${bot_id} files after archive via MCP`, ctx.mcpReq.signal);
          } catch {
            // The archive and registry write are already done; a leftover file is harmless.
          }
        }
        const data = {
          action: "delete",
          bot_id,
          archive_path: archivePath,
          archived_files: archivedFiles,
          open_positions: openPositions.length,
          removed_from_registry: true,
          commit_sha: write.commit_sha,
          file_sha: write.sha,
        };
        const md = [
          `Deleted bot \`${bot_id}\` from \`data/bots.json\`.`,
          `Archived to \`${archivePath}/\`: ${archivedFiles.join(", ")}.`,
          `Open positions kept in the archive: ${openPositions.length}.`,
          "The bot no longer appears in paper_bot_list_bots or the dashboard. Restore by hand from the archive folder if needed.",
        ].join("\n");
        return render(data, md, response_format);
      }),
  );

  server.registerTool(
    "paper_bot_run_backtest",
    {
      title: "Run a backtest request",
      description:
        "Dispatch the backtest workflow (backtest.yml) with optional backtest-only rule settings as workflow inputs. Default settings {} runs the normal backtest and writes data/backtest/results.json; custom settings or split=true writes data/backtest/requests/<request_name>.json. Fees, risk and leverage are fixed and cannot be set here. No live bot is changed.",
      inputSchema: z.strictObject({
        settings: z
          .looseObject({
            entry_ma: z.number().optional().describe("Fast entry average in bars (integer 20-200)"),
            exit_ma: z.number().optional().describe("Exit average in bars (integer 20-200)"),
            breakout: z.number().optional().describe("Breakout lookback in bars (integer 5-120)"),
            slope_lb: z.number().optional().describe("Average slope lookback in bars (integer 1-20)"),
            stop_mode: z.enum(["pct", "atr"]).optional().describe("Stop type: pct (percent) or atr (ATR multiple)"),
            stop_value: z.number().optional().describe("Stop size: fraction below entry for pct, or ATR multiple for atr"),
            regime: z.boolean().optional().describe("true adds the daily 200-day regime filter"),
            timeframe: z.enum(["4h", "1d"]).optional().describe("Backtest candle size: 4h (default) or 1d"),
          })
          .default({})
          .describe("Backtest-only rule settings. Leave empty for the live rules. Unknown fields, fees, risk and leverage are refused."),
        split: z.boolean().default(false).describe("true runs the development and held-out parts separately (--split)"),
        request_name: z
          .string()
          .regex(/^[a-z0-9][a-z0-9-]{1,40}$/)
          .optional()
          .describe("Name for a custom request result file. Default: backtest-<UTC timestamp>."),
        response_format: ResponseFormatSchema,
      }),
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
    },
    async ({ settings, split, request_name, response_format }, ctx) =>
      runTool(async () => {
        const rawSettings = isRecord(settings) ? settings : {};
        const allowed: Record<string, string> = {
          entry_ma: "integer 20-200",
          exit_ma: "integer 20-200",
          breakout: "integer 5-120",
          slope_lb: "integer 1-20",
          stop_mode: "'pct' or 'atr'",
          stop_value: "number > 0 (pct max 0.5, atr max 20)",
          regime: "true or false",
          timeframe: "'4h' or '1d'",
        };
        const unknown = Object.keys(rawSettings).filter((k) => !(k in allowed));
        if (unknown.length) {
          throw new ValidationError(
            `Unknown backtest setting(s) ${unknown.map((k) => `'${k}'`).join(", ")}. Allowed settings: ${Object.keys(allowed).join(", ")}. Fees, risk rules, leverage and live bot settings cannot be set here.`,
          );
        }
        const clean: JsonObject = {};
        const intSetting = (key: string, min: number, max: number): void => {
          if (rawSettings[key] === undefined) return;
          const v = rawSettings[key];
          if (typeof v !== "number" || !Number.isInteger(v) || v < min || v > max) {
            throw new ValidationError(`${key} must be a whole number from ${min} to ${max}.`);
          }
          clean[key] = v;
        };
        intSetting("entry_ma", 20, 200);
        intSetting("exit_ma", 20, 200);
        intSetting("breakout", 5, 120);
        intSetting("slope_lb", 1, 20);
        if (rawSettings.stop_mode !== undefined) {
          if (rawSettings.stop_mode !== "pct" && rawSettings.stop_mode !== "atr") {
            throw new ValidationError("stop_mode must be 'pct' or 'atr'.");
          }
          clean.stop_mode = rawSettings.stop_mode;
        }
        if (rawSettings.stop_value !== undefined) {
          const v = rawSettings.stop_value;
          if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) {
            throw new ValidationError("stop_value must be a number greater than 0.");
          }
          const mode = clean.stop_mode ?? "pct";
          if (mode === "pct" && v > 0.5) throw new ValidationError("stop_value for stop_mode 'pct' must be at most 0.5 (50%).");
          if (mode === "atr" && v > 20) throw new ValidationError("stop_value for stop_mode 'atr' must be at most 20.");
          clean.stop_value = v;
        }
        if (rawSettings.regime !== undefined) {
          if (typeof rawSettings.regime !== "boolean") throw new ValidationError("regime must be true or false.");
          clean.regime = rawSettings.regime;
        }
        if (rawSettings.timeframe !== undefined) {
          if (rawSettings.timeframe !== "4h" && rawSettings.timeframe !== "1d") {
            throw new ValidationError("timeframe must be '4h' or '1d' for a backtest.");
          }
          clean.timeframe = rawSettings.timeframe;
        }
        const custom = Object.keys(clean).length > 0 || split;
        const stamp = new Date().toISOString().replace(/[-:TZ]/g, "").slice(0, 14);
        const name = request_name || `backtest-${stamp}`;
        const inputs: Record<string, string> = {
          settings: JSON.stringify(clean),
          split: split ? "true" : "false",
          request_name: name,
        };
        const sent = await github.dispatchWorkflow(BACKTEST_WORKFLOW, inputs, ctx.mcpReq.signal);
        const outputFile = custom ? `data/backtest/requests/${name}.json` : "data/backtest/results.json";
        const data: JsonObject = {
          action: "run_backtest",
          ...dispatchPayload(repo, sent.ref, sent.workflow, sent.inputs),
          settings: clean,
          split,
          request_name: name,
          output_file: outputFile,
          note: "The workflow refreshes market data, runs tests, runs the backtest and commits the result file. It does not change any live bot, fee, risk or leverage setting.",
        };
        const md = [
          "Backtest requested: the backtest-data workflow was dispatched.",
          `- Workflow: \`${sent.workflow}\` on \`${sent.ref}\``,
          `- Settings sent: \`${JSON.stringify(clean)}\`${split ? " with split=true" : ""}`,
          `- Inputs sent: \`${JSON.stringify(sent.inputs)}\``,
          `- Expected result file: \`${outputFile}\``,
          `- Runs: ${asString(data.run_url)}`,
          "When the run finishes, the result is committed to the repo. No live bot or fee, risk or leverage setting changes.",
        ].join("\n");
        return render(data, md, response_format);
      }),
  );
}

export function registerTools(server: McpServer, github: GitHubClient, repo: string): void {
  registerReadTools(server, github);
  registerActTools(server, github, repo);
}

export function createServer(github: GitHubClient, repo: string): McpServer {
  const server = new McpServer({ name: "kraken-paper-bot-mcp-server", version: "1.0.0" });
  registerTools(server, github, repo);
  return server;
}

// Keep the import used in type positions and make accidental duplicate names a compile error.
export type { AppError };
