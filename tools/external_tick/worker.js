// Primary free ticker for the paper-bot (Cloudflare Worker cron).
//
// Every 5 minutes this Worker asks GitHub to start the paper-bot workflow
// (`.github/workflows/bot.yml`) through the workflow_dispatch API. GitHub's own
// `*/5` cron in bot.yml stays as a backup. The workflow's guard skips a run
// when the last tick finished less than 10 minutes ago, so a doubled tick (from
// this Worker, from GitHub's cron, or a manual run) returns cleanly and does
// nothing. Each bot also records its last processed candle, so a candle can
// never be traded twice.
//
// What the owner must do (plain steps are in docs/PLATFORM.md):
//   1. Create a GitHub fine-grained token for the kraken-paper-bot repo only,
//      with Repository permissions -> Actions: Read and write. Do NOT put the
//      token in a file in this repo.
//   2. From this folder: `npx wrangler secret put GITHUB_TOKEN` (paste it).
//   3. `npx wrangler deploy` (the every-5-minute cron is in wrangler.toml).
//   4. Test it once: wait for the next run in the GitHub Actions tab, or use
//      cron-job.org's Test run if you chose that free second option.
//
// Dispatch URL: https://api.github.com/repos/mkuhtze-code/kraken-paper-bot/actions/workflows/bot.yml/dispatches
// Method: POST, body: {"ref":"main"}, header: Authorization: Bearer <token>.
// Nothing in this file places an order or touches bot money.

const DISPATCH_URL = "https://api.github.com/repos/mkuhtze-code/kraken-paper-bot/actions/workflows/bot.yml/dispatches";

export default {
  async scheduled(event, env, ctx) {
    if (!env.GITHUB_TOKEN) {
      console.error("paper-bot dispatch skipped: the GITHUB_TOKEN Worker secret is not set");
      return;
    }
    const res = await fetch(DISPATCH_URL, {
      method: "POST",
      headers: {
        "Authorization": "Bearer " + env.GITHUB_TOKEN,
        "Accept": "application/vnd.github+json",
        "User-Agent": "kraken-paper-bot-external-tick",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main" }),
    });
    if (res.status !== 204) {
      console.error("paper-bot dispatch failed: HTTP " + res.status + " " + (await res.text()).slice(0, 200));
    }
  },

  // Open the Worker URL in a browser to see that it is deployed. This GET
  // never calls GitHub; only the cron (scheduled) does.
  async fetch(request, env, ctx) {
    return new Response(
      "paper-bot tick worker is running. Its cron asks GitHub to start bot.yml every 5 minutes.\n",
      { status: 200, headers: { "Content-Type": "text/plain; charset=utf-8" } }
    );
  },
};
