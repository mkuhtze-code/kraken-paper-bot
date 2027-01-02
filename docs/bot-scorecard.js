/* Pure helpers for the bot manage-page backtest score card.
 * No DOM, no network: used by docs/app.js and testable with node.
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.BotScorecard = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  function num(v) {
    if (v === null || v === undefined || v === "") return null;
    var x = Number(v);
    return isFinite(x) ? x : null;
  }

  function hasKey(obj, key) {
    return !!(obj && typeof obj === "object" && Object.prototype.hasOwnProperty.call(obj, key));
  }

  function pick(obj, key, fallback) {
    if (hasKey(obj, key) && obj[key] !== undefined && obj[key] !== null) return obj[key];
    var f = fallback;
    if (hasKey(f, key) && f[key] !== undefined && f[key] !== null) return f[key];
    return null;
  }

  // undefined means the dashboard snapshot does not carry this field; such a
  // key is skipped in the stale comparison instead of producing a false stale.
  function rawPick(st, b, key) {
    if (hasKey(st, key)) return st[key];
    if (hasKey(b, key)) return b[key];
    return undefined;
  }
  function numOrUndef(v) {
    if (v === undefined) return undefined;
    return num(v);
  }
  function strOrUndef(v) {
    if (v === undefined) return undefined;
    return v == null ? null : String(v);
  }

  // Current saved settings in the same keys the Python tool stores in
  // settings_used. Reads the dashboard snapshot (bot fields + bot.settings).
  function currentSettings(b) {
    b = b || {};
    var st = b.settings || {}, out = {};
    var makerRaw = rawPick(st, b, "maker_entry");
    var maker = makerRaw === undefined ? !!b.maker_entry : !!makerRaw;
    var symbols = b.symbols || [];
    out.symbols = symbols.join(",");
    out.market = strOrUndef(rawPick(st, b, "market"));
    out.timeframe = strOrUndef(rawPick(st, b, "timeframe"));
    out.strategy = strOrUndef(rawPick(st, b, "strategy"));
    out.strategy_id = b.strategy_id === undefined ? undefined : (b.strategy_id == null ? null : String(b.strategy_id));
    out.profile = b.profile === undefined ? undefined : (b.profile == null ? null : String(b.profile));
    out.data_source = b.data_source === undefined ? undefined : (b.data_source == null ? null : String(b.data_source));
    out.wallet = numOrUndef(b.wallet !== undefined ? b.wallet : st.wallet);
    out.starting_balance = numOrUndef(b.pool_member === true && b.pool_slice != null ? b.pool_slice : (b.wallet !== undefined ? b.wallet : st.wallet));
    out.ma_period = numOrUndef(rawPick(st, b, "ma_period"));
    out.breakout = numOrUndef(rawPick(st, b, "breakout"));
    out.slope_lb = numOrUndef(rawPick(st, b, "slope_lb"));
    out.exit_ma = numOrUndef(rawPick(st, b, "exit_ma"));
    out.entry_type = strOrUndef(rawPick(st, b, "entry_type"));
    out.stop_mode = strOrUndef(rawPick(st, b, "stop_mode"));
    out.stop_value = numOrUndef(rawPick(st, b, "stop_value"));
    out.atr_period = numOrUndef(rawPick(st, b, "atr_period"));
    out.take_profit_r = numOrUndef(rawPick(st, b, "take_profit_r"));
    out.volume_gate = rawPick(st, b, "volume_gate") === undefined ? undefined : !!rawPick(st, b, "volume_gate");
    out.volume_lookback = numOrUndef(rawPick(st, b, "volume_lookback"));
    out.volume_factor = numOrUndef(rawPick(st, b, "volume_factor"));
    out.volume_direction = rawPick(st, b, "volume_direction") === undefined ? undefined : !!rawPick(st, b, "volume_direction");
    var allowRaw = rawPick(st, b, "allow_shorts");
    out.allow_shorts = allowRaw === undefined ? undefined : !!allowRaw;
    out.pivot_n = numOrUndef(rawPick(st, b, "pivot_n"));
    out.wick_ratio = numOrUndef(rawPick(st, b, "wick_ratio"));
    out.trend_ma = numOrUndef(rawPick(st, b, "trend_ma"));
    out.stop_atr = numOrUndef(rawPick(st, b, "stop_atr"));
    out.band_candle_minutes = numOrUndef(rawPick(st, b, "band_candle_minutes"));
    out.band_candles = numOrUndef(rawPick(st, b, "band_candles"));
    out.max_band_atr = numOrUndef(rawPick(st, b, "max_band_atr"));
    out.exit_mode = strOrUndef(rawPick(st, b, "exit_mode"));
    var freshRaw = rawPick(st, b, "fresh_breakout");
    out.fresh_breakout = freshRaw === undefined ? undefined : (freshRaw == null ? null : !!freshRaw);
    out.pullback_n = numOrUndef(rawPick(st, b, "pullback_n"));
    out.pullback_test = strOrUndef(rawPick(st, b, "pullback_test"));
    out.risk_mode = strOrUndef(rawPick(st, b, "risk_mode"));
    out.risk_value = numOrUndef(rawPick(st, b, "risk_value"));
    out.leverage = numOrUndef(b.leverage !== undefined ? b.leverage : st.leverage);
    out.leverage_max = numOrUndef(b.leverage_max !== undefined ? b.leverage_max : st.leverage_max);
    out.maker_entry = maker;
    out.fee_model = strOrUndef(rawPick(st, b, "fee_model"));
    var feePctKey = maker ? "maker_fee_pct" : "taker_fee_pct";
    var feePct = numOrUndef(rawPick(st, b, feePctKey));
    out.fee_pct_used = feePct === undefined ? undefined : (feePct == null ? null : Math.round(feePct * 1e6) / 1e6);
    var slipMode = rawPick(st, b, "slippage_mode");
    out.slippage_mode = strOrUndef(slipMode);
    if (hasKey(st, "slippage_by_symbol_bps")) {
      var savedMap = st.slippage_by_symbol_bps || {};
      var fallbackBps = num(st.slippage_bps);
      if (fallbackBps == null) fallbackBps = 1.55;
      var eff = {};
      symbols.forEach(function (sym) {
        var v = slipMode === "measured" ? (savedMap[sym] != null ? savedMap[sym] : fallbackBps) : 0;
        eff[sym] = Math.round(Number(v) * 1e6) / 1e6;
      });
      out.slippage_by_symbol_bps = eff;
    } else {
      out.slippage_by_symbol_bps = undefined;
    }
    return out;
  }

  // Keys that cannot be reconstructed from the dashboard snapshot are skipped
  // in the stale comparison; all saved rule, risk, cost and size inputs count.
  var SKIP_COMPARE = { risk_pct_used: 1, slippage_pct_used: 1, pool_member: 1 };

  function same(a, b) {
    if (a === null || a === undefined) return b === null || b === undefined;
    if (b === null || b === undefined) return false;
    if (typeof a === "number" || typeof b === "number") {
      var x = num(a), y = num(b);
      if (x === null || y === null) return false;
      if (Math.abs(x - y) <= 1e-9 * Math.max(1, Math.abs(x), Math.abs(y))) return true;
      // tolerate 6-decimal storage rounding on bps maps
      return Math.abs(x - y) <= 5e-7;
    }
    if (typeof a === "boolean" || typeof b === "boolean") return !!a === !!b;
    if (typeof a === "object" && typeof b === "object") {
      var ka = Object.keys(a).sort(), kb = Object.keys(b).sort();
      if (ka.length !== kb.length) return false;
      for (var i = 0; i < ka.length; i++) {
        if (ka[i] !== kb[i]) return false;
        if (!same(a[ka[i]], b[kb[i]])) return false;
      }
      return true;
    }
    return String(a) === String(b);
  }

  function staleKeys(bot, result) {
    if (!result || !result.settings_used) return [];
    var cur = currentSettings(bot), used = result.settings_used, out = [];
    Object.keys(used).forEach(function (k) {
      if (SKIP_COMPARE[k]) return;
      if (cur[k] === undefined) return;
      if (used[k] === null && cur[k] === null) return;
      if (!same(cur[k], used[k])) out.push(k);
    });
    return out;
  }

  function isStale(bot, result) {
    return staleKeys(bot, result).length > 0;
  }

  // Gate V2 label and reason from the stored verdict (pass/fail border maths
  // itself lives in gate_v2.py; the page shows exactly what the server scored).
  function scoreHeadline(result) {
    var v = result && result.gate_v2;
    if (!v) return { passed: null, label: "No Gate V2 score", reason: "" };
    if (v.passed) return { passed: true, label: "PASS", reason: "All Gate V2 thresholds met." };
    var reasons = v.reasons && v.reasons.length ? v.reasons.join("; ") : "One or more Gate V2 thresholds failed.";
    return { passed: false, label: "FAIL", reason: reasons };
  }

  return {
    currentSettings: currentSettings,
    staleKeys: staleKeys,
    isStale: isStale,
    scoreHeadline: scoreHeadline,
    same: same
  };
});
