/* Three-level aggressiveness control for bot create/edit and results.
   The level sets money risk, leverage cap and the drawdown pause only.
   It never changes the backtest pass test. Pure functions, no DOM. */
(function (global) {
  "use strict";
  var LEVELS = [
    { id: "conservative", label: "Conservative", risk_pct: 0.005, leverage: 1, drawdown_pause_pct: 10,
      note: "0.5% risk per trade, 1x leverage, pauses at 10% drawdown." },
    { id: "balanced", label: "Balanced", risk_pct: 0.01, leverage: 1, drawdown_pause_pct: 25,
      note: "1% risk per trade, 1x leverage, pauses at 25% drawdown." },
    { id: "aggressive", label: "Aggressive", risk_pct: 0.02, leverage: 2, drawdown_pause_pct: 40,
      note: "2% risk per trade, leverage up to 2x (never above the bot ceiling), pauses at 40% drawdown." }
  ];
  var BY_ID = {};
  LEVELS.forEach(function (l) { BY_ID[l.id] = l; });

  function normalise(level) {
    var key = String(level == null ? "" : level).trim().toLowerCase();
    return BY_ID[key] ? key : "balanced";
  }
  function get(level) {
    return BY_ID[normalise(level)];
  }
  function levels() {
    return LEVELS.map(function (l) { return { id: l.id, label: l.label, risk_pct: l.risk_pct,
      leverage: l.leverage, drawdown_pause_pct: l.drawdown_pause_pct, note: l.note }; });
  }
  function apply(level, opts) {
    opts = opts || {};
    var l = get(level);
    var cap = Number(opts.max_leverage != null ? opts.max_leverage : opts.leverage_max);
    if (!isFinite(cap) || cap < 1) cap = 5;
    if (l.id === "aggressive") cap = Math.min(2, cap);
    else cap = Math.min(1, cap);
    var lev = Math.min(l.leverage, cap);
    if (!(lev >= 1)) lev = 1;
    return {
      level: l.id, label: l.label,
      risk_mode: "pct", risk_pct: l.risk_pct, risk_pct_100: l.risk_pct * 100,
      risk_value: l.risk_pct,
      leverage: lev, leverage_max: cap,
      drawdown_pause_pct: l.drawdown_pause_pct,
      summary: l.label + " \u00b7 " + (l.risk_pct * 100).toFixed(1) + "% risk \u00b7 " +
        lev + "x leverage \u00b7 pauses at " + l.drawdown_pause_pct + "% drawdown"
    };
  }
  function forBot(bot) {
    bot = bot || {};
    var explicit = bot.aggressiveness && BY_ID[String(bot.aggressiveness).toLowerCase()];
    var base = apply(explicit ? explicit.id : "balanced", { max_leverage: bot.leverage_max });
    var pause = bot.drawdown_pause_pct != null ? Number(bot.drawdown_pause_pct) : base.drawdown_pause_pct;
    if (!isFinite(pause)) pause = base.drawdown_pause_pct;
    var lev = bot.leverage != null ? Number(bot.leverage) : base.leverage;
    if (!isFinite(lev) || lev < 1) lev = base.leverage;
    var riskPct = base.risk_pct_100;
    if (bot.risk_mode === "pct" && bot.risk_value != null && explicit) {
      var rv = Number(bot.risk_value) * 100;
      if (isFinite(rv)) riskPct = rv;
    }
    return {
      level: explicit ? explicit.id : "balanced",
      label: base.label,
      explicit: !!explicit,
      risk_pct: base.risk_pct,
      risk_pct_100: riskPct,
      leverage: lev,
      leverage_max: bot.leverage_max != null ? Number(bot.leverage_max) : base.leverage_max,
      drawdown_pause_pct: pause,
      summary: base.label + " \u00b7 " + riskPct.toFixed(1) + "% risk \u00b7 " + lev + "x leverage \u00b7 pauses at " + pause + "% drawdown"
    };
  }
  function summary(level, opts) {
    return apply(level, opts).summary;
  }

  var api = { LEVELS: LEVELS, levels: levels, normalise: normalise, get: get,
    apply: apply, forBot: forBot, summary: summary };
  global.Aggressiveness = api;
  if (typeof module === "object" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
