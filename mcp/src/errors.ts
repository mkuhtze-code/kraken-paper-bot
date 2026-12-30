/** Errors whose messages are safe and useful to show to the MCP caller. */
export class AppError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message);
    this.name = new.target.name;
  }
}

export class ConfigError extends AppError {}

export class ValidationError extends AppError {}

export class GitHubError extends AppError {}

export class RateLimitError extends AppError {}

export class UserError extends AppError {}

/** Turn any thrown value into a plain message for a tool result. Never include a stack. */
export function plainErrorMessage(error: unknown): string {
  if (error instanceof AppError) return error.message;
  if (error instanceof Error && error.name === "AbortError") {
    return "The request was cancelled or timed out. Try again.";
  }
  if (error instanceof Error && error.name === "TimeoutError") {
    return "GitHub did not answer in time. Try again in a moment.";
  }
  return "Unexpected server error. Try again. If it keeps failing, check the Worker logs.";
}
