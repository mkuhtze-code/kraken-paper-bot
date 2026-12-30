import {
  ConfigError,
  GitHubError,
  RateLimitError,
  ValidationError,
} from "./errors.js";
import {
  DEFAULT_BRANCH,
  DEFAULT_RATE_LIMIT_MAX,
  DEFAULT_RATE_LIMIT_WINDOW_MS,
  DEFAULT_REPO,
  GITHUB_TIMEOUT_MS,
} from "./constants.js";

export interface CacheEntry {
  text: string;
  etag: string | null;
  expiresAt: number;
  contentType: string;
}

/** Small in-isolate cache. Bursts of calls reuse one GitHub response. */
export class ReadCache {
  private readonly entries = new Map<string, CacheEntry>();

  constructor(private readonly maxEntries = 120) {}

  get(key: string, now = Date.now()): CacheEntry | undefined {
    const entry = this.entries.get(key);
    if (!entry) return undefined;
    if (entry.expiresAt <= now) return entry; // stale: caller may revalidate with ETag
    return entry;
  }

  fresh(key: string, now = Date.now()): CacheEntry | undefined {
    const entry = this.entries.get(key);
    return entry && entry.expiresAt > now ? entry : undefined;
  }

  set(key: string, entry: CacheEntry): void {
    if (this.entries.size >= this.maxEntries && !this.entries.has(key)) {
      const oldest = this.entries.keys().next().value;
      if (oldest !== undefined) this.entries.delete(oldest);
    }
    this.entries.set(key, entry);
  }

  delete(key: string): void {
    this.entries.delete(key);
  }

  clear(): void {
    this.entries.clear();
  }

  get size(): number {
    return this.entries.size;
  }
}

/** Sliding-window limiter so a burst cannot spend the GitHub API quota. */
export class SlidingWindowLimiter {
  private stamps: number[] = [];

  constructor(
    readonly maxRequests = DEFAULT_RATE_LIMIT_MAX,
    readonly windowMs = DEFAULT_RATE_LIMIT_WINDOW_MS,
    private readonly now: () => number = Date.now,
  ) {}

  take(): void {
    const t = this.now();
    const cutoff = t - this.windowMs;
    while (this.stamps.length && this.stamps[0] <= cutoff) this.stamps.shift();
    if (this.stamps.length >= this.maxRequests) {
      const waitMs = Math.max(1, this.stamps[0] + this.windowMs - t);
      const seconds = Math.ceil(waitMs / 1000);
      throw new RateLimitError(
        `Too many GitHub requests from this Worker. Wait ${seconds} second(s) and try again. Cached reads still work.`,
      );
    }
    this.stamps.push(t);
  }
}

export interface GitHubClientOptions {
  token?: string;
  repo?: string;
  branch?: string;
  fetchImpl?: typeof fetch;
  cache?: ReadCache;
  limiter?: SlidingWindowLimiter;
  now?: () => number;
  timeoutMs?: number;
}

export interface GitHubFile {
  text: string;
  sha: string;
}

export interface GitHubWriteResult {
  sha: string | null;
  commit_sha: string | null;
}

export interface GitHubDispatchResult {
  workflow: string;
  ref: string;
  inputs: Record<string, string>;
}

const RETRYABLE_STATUS = new Set([500, 502, 503, 504]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function safeMessageFromBody(body: unknown): string {
  if (!isRecord(body)) return "";
  const msg = body.message;
  return typeof msg === "string" ? msg.slice(0, 240) : "";
}

function b64encode(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary);
}

function b64decode(text: string): string {
  const binary = atob(text);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

function encodePath(path: string): string {
  const parts = path.split("/").filter((p) => p.length > 0);
  if (!parts.length || parts.some((p) => p === "." || p === "..")) {
    throw new ValidationError(`Invalid repository path '${path}'.`);
  }
  return parts.map((p) => encodeURIComponent(p)).join("/");
}

export class GitHubClient {
  readonly repo: string;
  readonly branch: string;
  private readonly token: string;
  private readonly fetchImpl: typeof fetch;
  private readonly cache: ReadCache;
  private readonly limiter: SlidingWindowLimiter;
  private readonly now: () => number;
  private readonly timeoutMs: number;
  private readonly inflight = new Map<string, Promise<CacheEntry>>();

  constructor(options: GitHubClientOptions = {}) {
    this.repo = options.repo || DEFAULT_REPO;
    this.branch = options.branch || DEFAULT_BRANCH;
    this.token = (options.token || "").trim();
    this.fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));
    this.cache = options.cache ?? new ReadCache();
    this.limiter = options.limiter ?? new SlidingWindowLimiter();
    this.now = options.now ?? Date.now;
    this.timeoutMs = options.timeoutMs ?? GITHUB_TIMEOUT_MS;
  }

  private assertToken(): void {
    if (!this.token) {
      throw new ConfigError(
        "The GITHUB_TOKEN Worker secret is not set. Set it with: npx wrangler secret put GITHUB_TOKEN",
      );
    }
  }

  private apiUrl(path: string, query = ""): string {
    return `https://api.github.com/repos/${encodeURIComponent(this.repo.split("/")[0] ?? "")}/${encodeURIComponent(this.repo.split("/")[1] ?? "")}${path}${query}`;
  }

  private headers(accept: string, extra: Record<string, string> = {}): Record<string, string> {
    this.assertToken();
    return {
      Authorization: `Bearer ${this.token}`,
      Accept: accept,
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "kraken-paper-bot-mcp-server",
      ...extra,
    };
  }

  private async request(
    url: string,
    init: RequestInit,
    signal?: AbortSignal,
  ): Promise<Response> {
    this.limiter.take();
    const timeout = AbortSignal.timeout(this.timeoutMs);
    const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;
    let response: Response;
    try {
      response = await this.fetchImpl(url, { ...init, signal: combined });
    } catch (error) {
      if (error instanceof Error && (error.name === "TimeoutError" || error.name === "AbortError")) {
        throw new GitHubError(
          error.name === "AbortError"
            ? "The request was cancelled. Try again."
            : "GitHub did not answer in time. Try again in a moment.",
        );
      }
      throw new GitHubError("Could not reach GitHub. Check the Worker network and try again.");
    }
    if (response.ok) return response;
    if (response.status === 304) return response;

    let body: unknown = null;
    let text = "";
    try {
      text = await response.text();
      body = text ? JSON.parse(text) : null;
    } catch {
      body = null;
    }
    const detail = safeMessageFromBody(body);

    if (response.status === 401) {
      throw new GitHubError(
        "GitHub rejected GITHUB_TOKEN. Check that the Worker secret GITHUB_TOKEN is valid and not expired.",
        401,
      );
    }
    if (response.status === 403) {
      const remaining = response.headers.get("x-ratelimit-remaining");
      const reset = response.headers.get("x-ratelimit-reset");
      const lower = detail.toLowerCase();
      if (remaining === "0" || lower.includes("rate limit")) {
        let when = "";
        if (reset) {
          const ts = Number(reset);
          if (Number.isFinite(ts) && ts > 0) when = ` until ${new Date(ts * 1000).toISOString()}`;
        }
        throw new GitHubError(
          `GitHub API rate limit reached. Wait${when} and try again.`,
          403,
        );
      }
      throw new GitHubError(
        `GITHUB_TOKEN does not have permission for this action on ${this.repo}. It needs Actions: Read and write, and Contents: Read and write.`,
        403,
      );
    }
    if (response.status === 404) {
      throw new GitHubError(
        `GitHub could not find that file or workflow in ${this.repo} on branch ${this.branch}.`,
        404,
      );
    }
    if (response.status === 409) {
      throw new GitHubError(
        "data/bots.json changed while this request ran. Call the tool again to retry with the newest file.",
        409,
      );
    }
    if (response.status === 422) {
      throw new GitHubError(
        `GitHub refused the request: ${detail || "the workflow inputs or file content are not valid."}`,
        422,
      );
    }
    if (RETRYABLE_STATUS.has(response.status)) {
      throw new GitHubError(`GitHub returned HTTP ${response.status}. Try again in a moment.`, response.status);
    }
    throw new GitHubError(
      `GitHub returned HTTP ${response.status}${detail ? `: ${detail}` : ""}.`,
      response.status,
    );
  }

  private rawHeaders(): string {
    return "application/vnd.github.raw+json";
  }

  private jsonHeaders(): string {
    return "application/vnd.github+json";
  }

  /** Read a file as text. Uses an ETag-validated cache; 304 responses do not spend the GitHub quota. */
  async readFile(path: string, ttlMs: number, signal?: AbortSignal): Promise<string> {
    const key = `raw:${this.repo}:${this.branch}:${path}`;
    const fresh = this.cache.fresh(key, this.now());
    if (fresh) return fresh.text;
    const running = this.inflight.get(key);
    if (running) return (await running).text;

    const task = this.fetchRawFile(path, key, ttlMs, signal);
    this.inflight.set(key, task);
    try {
      return (await task).text;
    } finally {
      this.inflight.delete(key);
    }
  }

  private async fetchRawFile(
    path: string,
    key: string,
    ttlMs: number,
    signal?: AbortSignal,
  ): Promise<CacheEntry> {
    const stale = this.cache.get(key, this.now());
    const extra: Record<string, string> = {};
    if (stale?.etag) extra["If-None-Match"] = stale.etag;
    const url = this.apiUrl(`/contents/${encodePath(path)}`, `?ref=${encodeURIComponent(this.branch)}`);
    const response = await this.request(
      url,
      { method: "GET", headers: this.headers(this.rawHeaders(), extra) },
      signal,
    );
    if (response.status === 304 && stale) {
      const refreshed: CacheEntry = { ...stale, expiresAt: this.now() + ttlMs };
      this.cache.set(key, refreshed);
      return refreshed;
    }
    const text = await response.text();
    const entry: CacheEntry = {
      text,
      etag: response.headers.get("etag"),
      expiresAt: this.now() + ttlMs,
      contentType: response.headers.get("content-type") || "",
    };
    this.cache.set(key, entry);
    return entry;
  }

  async readJson<T = unknown>(path: string, ttlMs: number, signal?: AbortSignal): Promise<T> {
    const text = await this.readFile(path, ttlMs, signal);
    try {
      return JSON.parse(text) as T;
    } catch {
      throw new GitHubError(`The file ${path} is not valid JSON. Check the repo file.`);
    }
  }

  /** Read a directory listing through the Contents API. */
  async readDirectory(path: string, ttlMs: number, signal?: AbortSignal): Promise<unknown[]> {
    const key = `dir:${this.repo}:${this.branch}:${path}`;
    const fresh = this.cache.fresh(key, this.now());
    if (fresh) return this.parseDirectory(fresh.text, path);
    const running = this.inflight.get(key);
    if (running) return this.parseDirectory((await running).text, path);

    const task = (async (): Promise<CacheEntry> => {
      const stale = this.cache.get(key, this.now());
      const extra: Record<string, string> = {};
      if (stale?.etag) extra["If-None-Match"] = stale.etag;
      const url = this.apiUrl(`/contents/${encodePath(path)}`, `?ref=${encodeURIComponent(this.branch)}`);
      const response = await this.request(
        url,
        { method: "GET", headers: this.headers(this.jsonHeaders(), extra) },
        signal,
      );
      if (response.status === 304 && stale) {
        const refreshed: CacheEntry = { ...stale, expiresAt: this.now() + ttlMs };
        this.cache.set(key, refreshed);
        return refreshed;
      }
      const text = await response.text();
      const entry: CacheEntry = {
        text,
        etag: response.headers.get("etag"),
        expiresAt: this.now() + ttlMs,
        contentType: response.headers.get("content-type") || "",
      };
      this.cache.set(key, entry);
      return entry;
    })();
    this.inflight.set(key, task);
    try {
      return this.parseDirectory((await task).text, path);
    } finally {
      this.inflight.delete(key);
    }
  }

  private parseDirectory(text: string, path: string): unknown[] {
    try {
      const parsed: unknown = JSON.parse(text);
      if (!Array.isArray(parsed)) throw new Error("not a list");
      return parsed;
    } catch {
      throw new GitHubError(`Could not read the directory ${path} from GitHub.`);
    }
  }

  /** Fresh read with SHA, for edits. Bypasses the read cache. */
  async getFileForWrite(path: string, signal?: AbortSignal): Promise<GitHubFile> {
    const url = this.apiUrl(`/contents/${encodePath(path)}`, `?ref=${encodeURIComponent(this.branch)}`);
    const response = await this.request(
      url,
      { method: "GET", headers: this.headers(this.jsonHeaders()) },
      signal,
    );
    let parsed: unknown;
    try {
      parsed = await response.json();
    } catch {
      throw new GitHubError(`Could not read ${path} from GitHub.`);
    }
    if (!isRecord(parsed) || typeof parsed.sha !== "string") {
      throw new GitHubError(`GitHub returned an unexpected answer for ${path}.`);
    }
    let text: string;
    if (typeof parsed.content === "string") {
      const cleaned = parsed.content.replace(/\s/g, "");
      try {
        text = b64decode(cleaned);
      } catch {
        throw new GitHubError(`Could not decode ${path} from GitHub.`);
      }
    } else {
      throw new GitHubError(`GitHub did not return the content of ${path}.`);
    }
    return { text, sha: parsed.sha };
  }

  /** Fresh directory listing for archive/delete moves. Returns [] when the folder does not exist. */
  async listDirectoryFresh(path: string, signal?: AbortSignal): Promise<Array<{ name: string; path: string; type: string; sha: string }>> {
    const url = this.apiUrl(`/contents/${encodePath(path)}`, `?ref=${encodeURIComponent(this.branch)}`);
    let response: Response;
    try {
      response = await this.request(
        url,
        { method: "GET", headers: this.headers(this.jsonHeaders()) },
        signal,
      );
    } catch (error) {
      if (error instanceof GitHubError && error.status === 404) return [];
      throw error;
    }
    if (response.status === 404) return [];
    let parsed: unknown;
    try {
      parsed = await response.json();
    } catch {
      throw new GitHubError(`Could not read the directory ${path} from GitHub.`);
    }
    if (!Array.isArray(parsed)) return [];
    const out: Array<{ name: string; path: string; type: string; sha: string }> = [];
    for (const entry of parsed) {
      if (
        isRecord(entry) &&
        typeof entry.name === "string" &&
        typeof entry.path === "string" &&
        typeof entry.type === "string" &&
        typeof entry.sha === "string"
      ) {
        out.push({ name: entry.name, path: entry.path, type: entry.type, sha: entry.sha });
      }
    }
    return out;
  }

  async putFile(
    path: string,
    text: string,
    sha: string | undefined,
    message: string,
    signal?: AbortSignal,
  ): Promise<GitHubWriteResult> {
    const url = this.apiUrl(`/contents/${encodePath(path)}`);
    const payload: Record<string, unknown> = {
      message,
      content: b64encode(text),
      branch: this.branch,
    };
    if (sha) payload.sha = sha;
    const body = JSON.stringify(payload);
    const response = await this.request(
      url,
      { method: "PUT", headers: this.headers(this.jsonHeaders(), { "Content-Type": "application/json" }), body },
      signal,
    );
    let parsed: unknown = null;
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }
    const commitSha =
      isRecord(parsed) && isRecord(parsed.commit) && typeof parsed.commit.sha === "string"
        ? parsed.commit.sha
        : null;
    const fileSha = isRecord(parsed) && isRecord(parsed.content) && typeof parsed.content.sha === "string"
      ? parsed.content.sha
      : null;
    // The next read must see the new file, not a cached copy.
    this.cache.delete(`raw:${this.repo}:${this.branch}:${path}`);
    this.cache.delete(`dir:${this.repo}:${this.branch}:${path}`);
    return { sha: fileSha, commit_sha: commitSha };
  }

  async deleteFile(path: string, sha: string, message: string, signal?: AbortSignal): Promise<void> {
    const url = this.apiUrl(`/contents/${encodePath(path)}`);
    const body = JSON.stringify({ message, sha, branch: this.branch });
    await this.request(
      url,
      { method: "DELETE", headers: this.headers(this.jsonHeaders(), { "Content-Type": "application/json" }), body },
      signal,
    );
    this.cache.delete(`raw:${this.repo}:${this.branch}:${path}`);
    this.cache.delete(`dir:${this.repo}:${this.branch}:${path}`);
  }

  async dispatchWorkflow(
    workflow: string,
    inputs: Record<string, string>,
    signal?: AbortSignal,
  ): Promise<GitHubDispatchResult> {
    if (!/^[a-z0-9][a-z0-9-]*\.yml$/.test(workflow)) {
      throw new ValidationError(`Invalid workflow name '${workflow}'.`);
    }
    const url = this.apiUrl(`/actions/workflows/${encodeURIComponent(workflow)}/dispatches`);
    const body = JSON.stringify({ ref: this.branch, inputs });
    const response = await this.request(
      url,
      { method: "POST", headers: this.headers(this.jsonHeaders(), { "Content-Type": "application/json" }), body },
      signal,
    );
    if (response.status !== 204) {
      throw new GitHubError(`GitHub did not accept the ${workflow} dispatch (HTTP ${response.status}).`);
    }
    return { workflow, ref: this.branch, inputs };
  }
}
