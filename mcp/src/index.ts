import { createMcpHandler, McpServer } from "@modelcontextprotocol/server";
import { guardRequest, type McpEnv } from "./auth.js";
import {
  DEFAULT_BRANCH,
  DEFAULT_RATE_LIMIT_MAX,
  DEFAULT_RATE_LIMIT_WINDOW_MS,
  DEFAULT_REPO,
} from "./constants.js";
import { GitHubClient, ReadCache, SlidingWindowLimiter } from "./github.js";
import { createServer } from "./tools.js";

// Shared across requests in one Worker isolate: bursts reuse cached reads and
// share one rate-limit window. No request state is kept between calls.
const sharedCache = new ReadCache();
const sharedLimiters = new Map<string, SlidingWindowLimiter>();

function limiterFor(env: McpEnv): SlidingWindowLimiter {
  const parsedMax = Number(env.GITHUB_RATE_LIMIT_MAX);
  const max = Number.isFinite(parsedMax) && parsedMax >= 1 ? Math.floor(parsedMax) : DEFAULT_RATE_LIMIT_MAX;
  const parsedWindow = Number(env.GITHUB_RATE_LIMIT_WINDOW_SECONDS);
  const windowMs =
    Number.isFinite(parsedWindow) && parsedWindow >= 1
      ? Math.floor(parsedWindow * 1000)
      : DEFAULT_RATE_LIMIT_WINDOW_MS;
  const key = `${max}:${windowMs}`;
  let limiter = sharedLimiters.get(key);
  if (!limiter) {
    limiter = new SlidingWindowLimiter(max, windowMs);
    sharedLimiters.set(key, limiter);
  }
  return limiter;
}

export function createGitHubClient(env: McpEnv): GitHubClient {
  return new GitHubClient({
    token: env.GITHUB_TOKEN,
    repo: env.GITHUB_REPO || DEFAULT_REPO,
    branch: env.GITHUB_BRANCH || DEFAULT_BRANCH,
    cache: sharedCache,
    limiter: limiterFor(env),
  });
}

const quietLogger = {
  debug: () => undefined,
  info: () => undefined,
  warn: () => undefined,
  error: () => undefined,
};

export async function handleRequest(request: Request, env: McpEnv): Promise<Response> {
  const rejected = await guardRequest(request, env);
  if (rejected) return rejected;

  const url = new URL(request.url);
  if (url.pathname !== "/mcp" && url.pathname !== "/") {
    return new Response(JSON.stringify({ error: "Not found. The MCP endpoint is /mcp." }), {
      status: 404,
      headers: { "Content-Type": "application/json; charset=utf-8" },
    });
  }

  const github = createGitHubClient(env);
  const repo = github.repo;
  const handler = createMcpHandler(
    () => createServer(github, repo) as McpServer,
    {
      legacy: "stateless",
      responseMode: "json",
      logger: quietLogger,
      // Do not print request headers, tokens or stack traces.
      onerror: () => undefined,
    },
  );
  return handler.fetch(request, {
    authInfo: {
      token: "bearer-authenticated",
      clientId: "mcp-bearer-client",
      scopes: ["paper-bot"],
    },
  });
}

export default {
  fetch(request: Request, env: McpEnv): Promise<Response> {
    return handleRequest(request, env);
  },
};
