import { ValidationError } from "./errors.js";

export const ALLOWED_BOT_FIELDS = [
  "id",
  "name",
  "market",
  "symbol",
  "data_source",
  "source_symbol",
  "timeframe",
  "enabled",
  "wallet",
  "profile",
  "strategy",
  "leverage",
  "leverage_max",
  "risk_mode",
  "risk_value",
  "day_entry",
  "day_exit",
  "maker_entry",
  "slippage_mode",
  "duration_days",
  "loss_cap_usd",
  "scorecard_exempt",
  "restart_token",
  "note",
  "paused",
] as const;

const ALLOWED_FIELD_SET = new Set<string>(ALLOWED_BOT_FIELDS);
const ID_RE = /^[a-z0-9][a-z0-9-]{1,31}$/;
const MARKETS = ["crypto", "stock", "forex"] as const;
const MARKET_ALIASES: Record<string, string> = { stocks: "stock", stock: "stock", crypto: "crypto", forex: "forex" };
const SUPPORTED_SYMBOLS: Record<string, readonly string[]> = {
  crypto: [
    "BTC/USD", "ETH/USD", "XRP/USD", "SOL/USD", "ADA/USD", "DOGE/USD",
    "AVAX/USD", "LINK/USD", "DOT/USD", "LTC/USD", "BCH/USD",
  ],
  forex: ["EUR/USD", "GBP/USD", "USD/JPY"],
  stock: ["NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "SPY"],
};
const TIMEFRAMES: Record<string, string> = { "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d" };
const ALLOWED_TIMEFRAMES: Record<string, readonly string[]> = {
  crypto: ["15m", "1h", "4h", "1d"],
  stock: ["1d"],
  forex: ["15m", "1h", "4h", "1d"],
};
const DEFAULT_TIMEFRAME: Record<string, string> = { crypto: "4h", stock: "1d", forex: "1d" };
const PROFILES: Record<string, { market: string; strategy: string }> = {
  "crypto-btceth-v2": { market: "crypto", strategy: "trend" },
  "crypto-daytrade": { market: "crypto", strategy: "daytrade" },
  "crypto-daytrade-median": { market: "crypto", strategy: "daytrade" },
  crypto: { market: "crypto", strategy: "trend" },
  stock: { market: "stock", strategy: "trend" },
  forex: { market: "forex", strategy: "trend" },
  "forex-orb": { market: "forex", strategy: "orb" },
};
const DEFAULT_PROFILE: Record<string, string> = { crypto: "crypto", stock: "stock", forex: "forex" };
const DAY_ENTRY_MODES = ["current", "confirm2", "fresh4h"];
const DAY_EXIT_MODES = ["filter_flip", "target_1.5", "target_2", "target_3", "trail_4h", "time_8", "time_16", "time_32"];
const HARD_MAX_LEVERAGE = 50;
const DEFAULT_LEVERAGE_CAP = 5;
const DEFAULT_LEVERAGE = 2;
const DEFAULT_RISK_PCT = 0.01;
const DEFAULT_RISK_USD = 250;
const DEFAULT_WALLET = 10000;

export interface NormalizedBot {
  id: string;
  name: string;
  market: string;
  symbols: string[];
  data_source: string;
  source_symbol?: string;
  timeframe: string;
  enabled: boolean;
  paused: boolean;
  wallet: number;
  profile: string;
  strategy: string;
  leverage: number;
  leverage_max: number;
  risk_mode: string;
  risk_value: number;
  day_entry: string;
  day_exit: string;
  maker_entry: boolean;
  slippage_mode: string;
  duration_days: number | null;
  loss_cap_usd: number | null;
  scorecard_exempt: boolean;
  restart_token?: string;
  note: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asNumber(value: unknown, label: string, botId: string): number {
  if (typeof value === "boolean") throw new ValidationError(`bot ${botId}: ${label} must be a number`);
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new ValidationError(`bot ${botId}: ${label} must be a number`);
    return value;
  }
  if (typeof value === "string" && value.trim() !== "") {
    const n = Number(value);
    if (Number.isFinite(n)) return n;
  }
  throw new ValidationError(`bot ${botId}: ${label} must be a number`);
}

function asBool(value: unknown, label: string, botId: string): boolean {
  if (typeof value !== "boolean") {
    throw new ValidationError(`bot ${botId}: ${label} must be true or false`);
  }
  return value;
}

function maybeInt(n: number): number {
  return Number.isInteger(n) ? n : n;
}

function canonicalSymbol(market: string, symbol: string): string {
  let raw = symbol.trim().toUpperCase();
  if (market === "crypto" && !raw.includes("/")) raw = `${raw}/USD`;
  if (market === "forex" && !raw.includes("/") && raw.length === 6) raw = `${raw.slice(0, 3)}/${raw.slice(3)}`;
  const allowed = SUPPORTED_SYMBOLS[market] ?? [];
  if (!allowed.includes(raw)) {
    throw new ValidationError(
      `no data for symbol '${symbol}' in market ${market}. Pick one of: ${allowed.join(", ")}`,
    );
  }
  return raw;
}

export function assertKnownBotFields(raw: Record<string, unknown>, context = "bot"): void {
  const unknown = Object.keys(raw).filter((key) => !ALLOWED_FIELD_SET.has(key));
  if (unknown.length) {
    const list = unknown.map((k) => `'${k}'`).join(", ");
    throw new ValidationError(
      `unknown field${unknown.length > 1 ? "s" : ""} ${list} in ${context}. Allowed fields: ${ALLOWED_BOT_FIELDS.join(", ")}. Fees and other settings are not bot fields.`,
    );
  }
}

export function validateBotEntry(raw: unknown, index = 0): NormalizedBot {
  if (!isRecord(raw)) throw new ValidationError(`bot #${index + 1} is not an object`);
  const bid = typeof raw.id === "string" ? raw.id.trim() : String(raw.id ?? "").trim();
  assertKnownBotFields(raw, `bot ${bid || `#${index + 1}`}`);
  if (!ID_RE.test(bid)) {
    throw new ValidationError(
      `bot id ${JSON.stringify(bid)} is not valid (use lower-case letters, digits, dash; 2-32 chars)`,
    );
  }
  const rawMarket = typeof raw.market === "string" ? raw.market.trim().toLowerCase() : "";
  const market = MARKET_ALIASES[rawMarket] ?? rawMarket;
  if (!MARKETS.includes(market as (typeof MARKETS)[number])) {
    throw new ValidationError(`bot ${bid}: market must be one of crypto, stock (stocks) or forex`);
  }
  const name = (typeof raw.name === "string" ? raw.name : bid).trim() || bid;

  let rawSymbols: string[];
  if (typeof raw.symbol === "string" && raw.symbol.trim()) {
    rawSymbols = [raw.symbol];
  } else if (
    Array.isArray(raw.symbol) &&
    raw.symbol.length > 0 &&
    raw.symbol.every((s) => typeof s === "string" && s.trim().length > 0)
  ) {
    rawSymbols = raw.symbol.map((s) => s as string);
  } else {
    throw new ValidationError("symbol must be a string or a non-empty list of strings");
  }
  const symbols = rawSymbols.map((s) => canonicalSymbol(market, s));

  const rawStrategy = typeof raw.strategy === "string" ? raw.strategy.trim().toLowerCase() : "";
  const strategy = rawStrategy || "trend";
  if (!["trend", "daytrade", "orb"].includes(strategy)) {
    throw new ValidationError(`bot ${bid}: strategy must be 'trend', 'daytrade' or 'orb'`);
  }

  const defaultTf = strategy === "orb" ? "15m" : DEFAULT_TIMEFRAME[market];
  const rawTf = typeof raw.timeframe === "string" ? raw.timeframe.trim().toLowerCase() : "";
  const timeframe = rawTf || defaultTf;
  if (!Object.prototype.hasOwnProperty.call(TIMEFRAMES, timeframe)) {
    throw new ValidationError(`bot ${bid}: timeframe must be one of 15m, 1h, 4h, 1d`);
  }
  if (strategy === "orb") {
    if (market !== "forex") throw new ValidationError(`bot ${bid}: ORB is for forex bots only`);
    if (timeframe !== "15m") throw new ValidationError(`bot ${bid}: forex ORB uses 15m candles (timeframe 15m)`);
  } else if (!(ALLOWED_TIMEFRAMES[market] ?? []).includes(timeframe)) {
    if (market === "stock") throw new ValidationError(`bot ${bid}: stock bots can only use timeframe 1d (free daily candles)`);
    throw new ValidationError(`bot ${bid}: ${market} bots use timeframe one of ${(ALLOWED_TIMEFRAMES[market] ?? []).join(", ")} (got ${timeframe})`);
  }

  let source = typeof raw.data_source === "string" ? raw.data_source.trim().toLowerCase() : "";
  if (strategy === "orb") {
    if (source && source !== "histdata") throw new ValidationError(`bot ${bid}: forex ORB uses data_source 'histdata'`);
    source = "histdata";
  } else if (!source) {
    if (market === "crypto") source = "kraken";
    else if (market === "stock") source = "yahoo";
    else source = ["15m", "1h", "4h"].includes(timeframe) ? "histdata" : "yahoo";
  }
  if (!["kraken", "binance", "yahoo", "histdata"].includes(source)) {
    throw new ValidationError(`bot ${bid}: data_source must be 'kraken', 'binance', 'yahoo' or 'histdata'`);
  }
  if (market === "crypto" && source !== "kraken" && source !== "binance") {
    throw new ValidationError(`bot ${bid}: crypto bots use data_source 'kraken' or 'binance' (spot)`);
  }
  if (market === "stock" && source !== "yahoo") {
    throw new ValidationError(`bot ${bid}: stock bots use data_source 'yahoo' (free daily candles)`);
  }
  if (market === "forex" && source === "yahoo" && timeframe !== "1d") {
    throw new ValidationError(
      `bot ${bid}: forex timeframe ${timeframe} uses data_source 'histdata' (15m bid data resampled); 'yahoo' is daily only`,
    );
  }

  let profileName = typeof raw.profile === "string" ? raw.profile.trim() : "";
  if (strategy === "daytrade") {
    if (market !== "crypto") {
      throw new ValidationError(`bot ${bid}: day trading is for crypto bots only (4h filter + 15m entries)`);
    }
    if (timeframe !== "15m") {
      throw new ValidationError(`bot ${bid}: day trading uses 15m candles with a 4h trend filter (timeframe 15m)`);
    }
    if (!profileName) profileName = "crypto-daytrade";
  } else if (strategy === "orb" && !profileName) {
    profileName = "forex-orb";
  }
  if (!profileName) profileName = DEFAULT_PROFILE[market] ?? market;
  const profile = PROFILES[profileName];
  if (!profile) throw new ValidationError(`bot ${bid}: unknown profile '${profileName}'`);
  if (profile.market !== market) {
    throw new ValidationError(`bot ${bid}: profile '${profileName}' is for market '${profile.market}', not '${market}'`);
  }
  if (strategy === "daytrade" && profile.strategy !== "daytrade") {
    throw new ValidationError(`bot ${bid}: day trading bots use profile 'crypto-daytrade' (got '${profileName}')`);
  }
  if (strategy === "trend" && profile.strategy === "daytrade") {
    throw new ValidationError(`bot ${bid}: profile 'crypto-daytrade' needs strategy 'daytrade'`);
  }
  if (strategy === "orb" && profile.strategy !== "orb") {
    throw new ValidationError(`bot ${bid}: ORB bots use profile 'forex-orb' (got '${profileName}')`);
  }
  if (strategy !== "orb" && profile.strategy === "orb") {
    throw new ValidationError(`bot ${bid}: profile 'forex-orb' needs strategy 'orb'`);
  }
  const levRaw = raw.leverage === undefined ? DEFAULT_LEVERAGE : raw.leverage;
  let lev = asNumber(levRaw, "leverage", bid);
  if (lev > HARD_MAX_LEVERAGE) {
    throw new ValidationError(`bot ${bid}: leverage ${lev} is above the hard maximum of ${HARD_MAX_LEVERAGE}`);
  }
  if (lev < 1) throw new ValidationError(`bot ${bid}: leverage must be between 1 and ${HARD_MAX_LEVERAGE}`);
  lev = maybeInt(lev);

  const capTop = market === "crypto" ? HARD_MAX_LEVERAGE : DEFAULT_LEVERAGE_CAP;
  const capRaw = raw.leverage_max === undefined ? Math.min(DEFAULT_LEVERAGE_CAP, capTop) : raw.leverage_max;
  let levMax = asNumber(capRaw, "leverage_max", bid);
  if (levMax > HARD_MAX_LEVERAGE) {
    throw new ValidationError(`bot ${bid}: leverage_max ${levMax} is above the hard maximum of ${HARD_MAX_LEVERAGE}`);
  }
  if (levMax < 1) throw new ValidationError(`bot ${bid}: leverage_max must be between 1 and ${HARD_MAX_LEVERAGE}`);
  if (market !== "crypto" && levMax > DEFAULT_LEVERAGE_CAP) {
    throw new ValidationError(`bot ${bid}: ${market} bots have leverage_max at most ${DEFAULT_LEVERAGE_CAP}`);
  }
  if (lev > levMax) {
    throw new ValidationError(`bot ${bid}: leverage ${lev} is above this bot's leverage_max of ${levMax}`);
  }
  levMax = maybeInt(levMax);

  const rawRiskMode = typeof raw.risk_mode === "string" ? raw.risk_mode.trim().toLowerCase() : "";
  const riskMode = rawRiskMode || "pct";
  if (!["pct", "usd"].includes(riskMode)) {
    throw new ValidationError(`bot ${bid}: risk_mode must be 'pct' or 'usd'`);
  }
  const riskDefault = riskMode === "pct" ? DEFAULT_RISK_PCT : DEFAULT_RISK_USD;
  const riskValue = asNumber(raw.risk_value === undefined ? riskDefault : raw.risk_value, "risk_value", bid);
  if (riskValue <= 0) throw new ValidationError(`bot ${bid}: risk_value must be greater than 0`);
  if (riskMode === "pct" && riskValue > 0.1) {
    throw new ValidationError(
      `bot ${bid}: risk_value for risk_mode 'pct' is a fraction of equity (0.01 = 1%); ${riskValue} is above the 10% maximum`,
    );
  }

  const rawDayEntry = typeof raw.day_entry === "string" ? raw.day_entry.trim().toLowerCase() : "";
  const rawDayExit = typeof raw.day_exit === "string" ? raw.day_exit.trim().toLowerCase() : "";
  let dayEntry = rawDayEntry || "current";
  let dayExit = rawDayExit || "filter_flip";
  if (strategy === "daytrade") {
    if (!DAY_ENTRY_MODES.includes(dayEntry)) {
      throw new ValidationError(`bot ${bid}: day_entry must be one of ${DAY_ENTRY_MODES.join(", ")}`);
    }
    if (!DAY_EXIT_MODES.includes(dayExit)) {
      throw new ValidationError(`bot ${bid}: day_exit must be one of ${DAY_EXIT_MODES.join(", ")}`);
    }
    if (dayExit !== "filter_flip") {
      throw new ValidationError(`bot ${bid}: day_exit '${dayExit}' is a backtest variant only; live bots use filter_flip`);
    }
  } else {
    dayEntry = "current";
    dayExit = "filter_flip";
  }

  const makerEntry = raw.maker_entry === undefined ? false : asBool(raw.maker_entry, "maker_entry", bid);
  const slippageMode = typeof raw.slippage_mode === "string" && raw.slippage_mode.trim()
    ? raw.slippage_mode.trim().toLowerCase() : "none";
  if (!["none", "measured"].includes(slippageMode)) {
    throw new ValidationError(`bot ${bid}: slippage_mode must be 'none' or 'measured'`);
  }
  const durationRaw = raw.duration_days;
  let durationDays: number | null = null;
  if (durationRaw !== undefined && durationRaw !== null && durationRaw !== "") {
    durationDays = asNumber(durationRaw, "duration_days", bid);
    if (durationDays <= 0) {
      throw new ValidationError(`bot ${bid}: duration_days must be greater than 0, or null for no limit`);
    }
  }
  const lossCapRaw = raw.loss_cap_usd;
  let lossCapUsd: number | null = null;
  if (lossCapRaw !== undefined && lossCapRaw !== null && lossCapRaw !== "") {
    lossCapUsd = asNumber(lossCapRaw, "loss_cap_usd", bid);
    if (lossCapUsd <= 0) {
      throw new ValidationError(`bot ${bid}: loss_cap_usd must be greater than 0, or null for no cap`);
    }
  }
  let restartToken: string | undefined;
  if (raw.restart_token !== undefined && raw.restart_token !== null && raw.restart_token !== "") {
    if (typeof raw.restart_token !== "string") throw new ValidationError(`bot ${bid}: restart_token must be a string`);
    restartToken = raw.restart_token.trim();
    if (restartToken.length > 80) throw new ValidationError(`bot ${bid}: restart_token must be at most 80 characters`);
  }
  const wallet = asNumber(raw.wallet === undefined ? DEFAULT_WALLET : raw.wallet, "wallet", bid);
  if (wallet <= 0) throw new ValidationError(`bot ${bid}: wallet must be positive`);
  const enabled = raw.enabled === undefined ? true : asBool(raw.enabled, "enabled", bid);
  const paused = raw.paused === undefined ? false : asBool(raw.paused, "paused", bid);
  const scorecardExempt = raw.scorecard_exempt === undefined ? false : asBool(raw.scorecard_exempt, "scorecard_exempt", bid);
  const note = typeof raw.note === "string" ? raw.note.trim() : "";
  let sourceSymbol: string | undefined;
  if (raw.source_symbol !== undefined && raw.source_symbol !== null && raw.source_symbol !== "") {
    if (typeof raw.source_symbol !== "string") {
      throw new ValidationError(`bot ${bid}: source_symbol must be a string`);
    }
    sourceSymbol = raw.source_symbol;
  }

  return {
    id: bid,
    name,
    market,
    symbols,
    data_source: source,
    ...(sourceSymbol ? { source_symbol: sourceSymbol } : {}),
    timeframe,
    enabled,
    paused,
    wallet,
    profile: profileName,
    strategy,
    leverage: lev,
    leverage_max: levMax,
    risk_mode: riskMode,
    risk_value: riskValue,
    day_entry: dayEntry,
    day_exit: dayExit,
    maker_entry: makerEntry,
    slippage_mode: slippageMode,
    duration_days: durationDays,
    loss_cap_usd: lossCapUsd,
    scorecard_exempt: scorecardExempt,
    ...(restartToken ? { restart_token: restartToken } : {}),
    note,
  };
}

/** Convert a validated bot into the shape stored in data/bots.json. */
export function serializeBot(bot: NormalizedBot): Record<string, unknown> {
  const entry: Record<string, unknown> = {
    id: bot.id,
    name: bot.name,
    market: bot.market,
    symbol: bot.symbols.length === 1 ? bot.symbols[0] : bot.symbols,
    data_source: bot.data_source,
    timeframe: bot.timeframe,
    enabled: bot.enabled,
    wallet: bot.wallet,
    profile: bot.profile,
    strategy: bot.strategy,
    leverage: bot.leverage,
    leverage_max: bot.leverage_max,
    risk_mode: bot.risk_mode,
    risk_value: bot.risk_value,
    maker_entry: bot.maker_entry,
  };
  if (bot.slippage_mode && bot.slippage_mode !== "none") entry.slippage_mode = bot.slippage_mode;
  if (bot.duration_days !== null) entry.duration_days = bot.duration_days;
  if (bot.loss_cap_usd !== null) entry.loss_cap_usd = bot.loss_cap_usd;
  if (bot.scorecard_exempt) entry.scorecard_exempt = true;
  if (bot.restart_token) entry.restart_token = bot.restart_token;
  if (bot.strategy === "daytrade") {
    entry.day_entry = bot.day_entry;
    entry.day_exit = bot.day_exit;
  }
  if (bot.note) entry.note = bot.note;
  if (bot.source_symbol) entry.source_symbol = bot.source_symbol;
  if (bot.paused) entry.paused = true;
  return entry;
}

export function normalizeRegistryDoc(doc: unknown): { version: number; bots: Record<string, unknown>[] } {
  if (!isRecord(doc) || !Array.isArray(doc.bots) || doc.bots.length === 0) {
    throw new ValidationError("data/bots.json must have a non-empty 'bots' list");
  }
  const seen = new Set<string>();
  const bots: Record<string, unknown>[] = [];
  doc.bots.forEach((raw, i) => {
    const bot = validateBotEntry(raw, i);
    if (seen.has(bot.id)) throw new ValidationError(`duplicate bot id '${bot.id}'`);
    seen.add(bot.id);
    bots.push(raw as Record<string, unknown>);
  });
  return { version: typeof doc.version === "number" ? doc.version : 1, bots };
}

export function botNotFoundMessage(botId: string, bots: Record<string, unknown>[]): string {
  const ids = bots
    .map((b) => (typeof b.id === "string" ? b.id : ""))
    .filter(Boolean)
    .sort();
  return `Unknown bot id '${botId}'. Available bot ids: ${ids.join(", ") || "(none)"}. Call paper_bot_list_bots to see them.`;
}
