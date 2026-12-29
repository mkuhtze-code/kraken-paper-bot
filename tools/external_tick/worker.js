// Optional free second trigger for the paper-bot tick (Cloudflare Worker cron).
//
// NOT required: GitHub's schedule and the bot.yml guard already run the bots.
// Use this only if GitHub's schedule is late (see README.md, "If ticks are
// late"). Every 15 minutes it asks GitHub to start the paper-bot workflow.
// The workflow's own guard and the bot's last-candle record stop double trades.
//
// What the owner must add:
//   1. A GitHub fine-grained token for the kraken-paper-bot repo only, with
//      "Actions: Read and write" permission. Do NOT put it in a file.
//   2. `npx wrangler secret put GITHUB_TOKEN` (paste the token when asked).
//   3. `npx wrangler deploy` (the cron is in wrangler.toml).
// Nothing in this file places an order or touches bot money.

export default {
  async scheduled(event, env, ctx) {
    const url = "https://api.github.com/repos/mkuhtze-code/kraken-paper-bot/actions/workflows/bot.yml/dispatches";
    const res = await fetch(url, {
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
};
