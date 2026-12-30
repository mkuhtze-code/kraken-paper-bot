export const DEFAULT_REPO = "mkuhtze-code/kraken-paper-bot";
export const DEFAULT_BRANCH = "main";
export const CHARACTER_LIMIT = 25_000;

export const TTL = {
  dynamic: 15_000,
  news: 30_000,
  registry: 30_000,
  researchIndex: 60_000,
  researchRun: 300_000,
} as const;

export const GITHUB_TIMEOUT_MS = 25_000;
export const DEFAULT_RATE_LIMIT_MAX = 30;
export const DEFAULT_RATE_LIMIT_WINDOW_MS = 60_000;

export const BOT_WORKFLOW = "bot.yml";
export const BACKTEST_WORKFLOW = "backtest.yml";

export const REPO_FILES = {
  registry: "data/bots.json",
  dashboard: "docs/data/dashboard.json",
  researchIndex: "docs/data/backtest/index.json",
  researchDir: "data/research",
  botDir: (id: string) => `data/bots/${id}`,
  botState: (id: string) => `data/bots/${id}/state.json`,
  botNews: (id: string) => `data/bots/${id}/news.json`,
} as const;
