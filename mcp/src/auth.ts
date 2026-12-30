export interface McpEnv {
  MCP_BEARER_TOKEN?: string;
  GITHUB_TOKEN?: string;
  GITHUB_REPO?: string;
  GITHUB_BRANCH?: string;
  GITHUB_RATE_LIMIT_MAX?: string;
  GITHUB_RATE_LIMIT_WINDOW_SECONDS?: string;
  [key: string]: unknown;
}

function jsonResponse(status: number, error: string, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify({ error }), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...headers },
  });
}

async function digest(value: string): Promise<Uint8Array> {
  const bytes = new TextEncoder().encode(value);
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  return new Uint8Array(hash);
}

function constantTimeEqual(a: Uint8Array, b: Uint8Array): boolean {
  const length = Math.max(a.length, b.length);
  let diff = a.length ^ b.length;
  for (let i = 0; i < length; i += 1) {
    diff |= (a[i] ?? 0) ^ (b[i] ?? 0);
  }
  return diff === 0;
}

function bearerToken(request: Request): string | null {
  const header = request.headers.get("authorization");
  if (!header) return null;
  const match = /^Bearer\s+(.+)$/i.exec(header.trim());
  if (!match) return null;
  const token = match[1].trim();
  return token.length ? token : null;
}

/**
 * Check Host/Origin first (blocks DNS rebinding), then the Worker bearer token.
 * Returns a Response on failure, or null when the request may proceed.
 * Never echoes the token in a response or a log.
 */
export async function guardRequest(request: Request, env: McpEnv): Promise<Response | null> {
  const url = new URL(request.url);
  const hostHeader = request.headers.get("host");
  if (hostHeader) {
    const host = hostHeader.split(":")[0].toLowerCase();
    if (host && host !== url.hostname.toLowerCase()) {
      return jsonResponse(403, "Host header does not match this Worker URL.");
    }
  }
  const origin = request.headers.get("origin");
  if (origin && origin !== url.origin) {
    return jsonResponse(403, "Origin is not allowed to call this MCP server.");
  }

  const expected = (env.MCP_BEARER_TOKEN || "").trim();
  if (!expected) {
    return jsonResponse(
      503,
      "Server is not configured: the MCP_BEARER_TOKEN Worker secret is not set. Set it with: npx wrangler secret put MCP_BEARER_TOKEN",
    );
  }
  const supplied = bearerToken(request);
  if (!supplied) {
    return jsonResponse(
      401,
      "Missing bearer token. Send the request with the header: Authorization: Bearer <your MCP_BEARER_TOKEN>",
      { "WWW-Authenticate": 'Bearer realm="kraken-paper-bot-mcp"' },
    );
  }
  const [a, b] = await Promise.all([digest(expected), digest(supplied)]);
  if (!constantTimeEqual(a, b)) {
    return jsonResponse(
      401,
      "Invalid bearer token. Check that the token in your MCP client matches the MCP_BEARER_TOKEN Worker secret.",
      { "WWW-Authenticate": 'Bearer realm="kraken-paper-bot-mcp"' },
    );
  }
  return null;
}

/** Exposed for tests. */
export const _authInternals = { jsonResponse, constantTimeEqual, bearerToken };
