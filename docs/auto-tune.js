/* Auto-tune core for the dashboard.
   Maps a bot's owner settings to the recorded-history search, then assigns
   candidate rule settings only when they beat the current settings on the
   unseen newest 30% block with the search's existing minimum-trade and
   ranking rules. Fees, spread and slippage stay the same or more expensive,
   and risk never goes up. Pure functions only: no DOM, fetch or GitHub calls.
*/
(function (global) {
  "use strict";
  var BT = global.BT;
  if (!BT && typeof require === "function") { try { BT = require("./backtest-engine.js"); } catch (e) {} }
  var BTSearch = global.BTSearch;
  if (!BTSearch && typeof require === "function") { try { BTSearch = require("./backtest-search.js"); } catch (e) {} }

  var SLIPPAGE_BY_SYMBOL_BPS = { "BTC/USD": 0.30, "ETH/USD": 0.75, "XRP/USD": 1.55, "SOL/USD": 1.32 };
  var DEFAULT_SLIPPAGE = 0.000155;
  var FEE = 0.0010;
  // Fee per fill by price source / data venue (docs/DAILY_PROFIT_FEASIBILITY.md
  // Part A, read 2026-12-30). Crypto backtest candles are Coinbase Exchange
  // data, so a crypto search uses Coinbase Exchange 0.60% taker (never the
  // cheaper Binance rate). Stock and forex series keep the 0.10% default;
  // ORB has no taker fee.
  var FEE_BY_SOURCE = { kraken: 0.0080, coinbase: 0.0060, binance: 0.0010, bybit: 0.0010 };
  var FEE_LABELS = {
    kraken: "Kraken Pro spot Tier 1 0.40% maker / 0.80% taker",
    coinbase: "Coinbase Exchange 0.40% maker / 0.60% taker (backtest candles)",
    binance: "Binance / Bybit spot Regular User 0.10% maker / 0.10% taker (default where no venue line exists)"
  };
  function feeForSource(source) {
    var s = String(source || "").toLowerCase();
    if (FEE_BY_SOURCE[s] != null) return FEE_BY_SOURCE[s];
    if (s.indexOf("kraken") >= 0) return FEE_BY_SOURCE.kraken;
    if (s.indexOf("coinbase") >= 0) return FEE_BY_SOURCE.coinbase;
    return FEE;
  }
  function seriesFee(market) {
    // The backtest page's crypto candles come from Coinbase Exchange.
    return String(market || "").toLowerCase() === "crypto" ? FEE_BY_SOURCE.coinbase : FEE;
  }
  var MIN_KEPT = "Kept your settings, nothing beat them on unseen data.";

  var TREND_DEFAULTS = {
    crypto: { entry_ma: 100, exit_ma: 100, breakout: 55, stop_mode: "atr", stop_value: 3.0, atr_period: 14, slope_lb: 5, risk_pct: 0.01 },
    stock: { entry_ma: 50, exit_ma: 50, breakout: 20, stop_mode: "atr", stop_value: 3.0, atr_period: 14, slope_lb: 5, risk_pct: 0.01 },
    forex: { entry_ma: 50, exit_ma: 50, breakout: 20, stop_mode: "atr", stop_value: 2.5, atr_period: 14, slope_lb: 5, risk_pct: 0.01 }
  };
  var PROFILE_DEFAULTS = {
    "crypto-btceth-v2": { entry_ma: 100, exit_ma: 100, breakout: 55, stop_mode: "pct", stop_value: 0.05, atr_period: 14, slope_lb: 5, risk_pct: 0.01 }
  };
  var ORB_DEFAULTS = {
    strategy: "orb", band_candle_minutes: 60, band_candles: 2, stop_mode: "band",
    stop_atr: 1.5, atr_period: 14, exit_mode: "day_close", max_band_atr: 6.0,
    risk_pct: 0.01, slippage: 0.0005, starting_balance: 10000, leverage: 1, leverage_max: 1, fee: 0
  };

  function num(v, fallback) {
    var n = Number(v);
    return isFinite(n) ? n : fallback;
  }
  function normalise(settings, isOrb) {
    if (BT && BT.normaliseOrbParams && isOrb) return BT.normaliseOrbParams(settings || {});
    if (BT && BT.normaliseParams) return BT.normaliseParams(settings || {});
    var out = {};
    Object.keys(settings || {}).forEach(function (k) { out[k] = settings[k]; });
    return out;
  }
  function isOrbBot(bot) {
    return !!bot && (bot.strategy === "orb" || bot.profile === "forex-orb");
  }
  function trendDefaults(marketOrProfile) {
    if (PROFILE_DEFAULTS[marketOrProfile]) return Object.assign({}, PROFILE_DEFAULTS[marketOrProfile]);
    return Object.assign({}, TREND_DEFAULTS[marketOrProfile] || TREND_DEFAULTS.crypto);
  }
  function riskFraction(input, fallback) {
    var mode = input && input.riskMode ? input.riskMode : "pct";
    var val = num(input && input.riskValue, null);
    if (val === null || val <= 0) return fallback;
    var r = mode === "usd" ? val / Math.max(1, num(input.wallet, 10000)) : val;
    return Math.min(0.01, Math.max(0.0001, r));
  }
  function slippageFor(input, profileSettings, isOrb) {
    if (isOrb) {
      var ps = profileSettings || {};
      return num(ps.slippage, ORB_DEFAULTS.slippage);
    }
    if (input && input.slippageMode === "measured") {
      var symbols = input.symbols || (input.symbol ? [input.symbol] : []);
      var worst = 0;
      if (symbols.length) {
        symbols.forEach(function (sym) {
          var bps = SLIPPAGE_BY_SYMBOL_BPS[sym];
          if (bps == null) bps = 1.55;
          if (bps > worst) worst = bps;
        });
      }
      if (worst > 0) return worst / 10000;
    }
    return DEFAULT_SLIPPAGE;
  }

  /* Build the search baseline from the create form or an existing bot's
     effective profile settings plus the owner's form values. */
  function buildSearchSettings(input) {
    input = input || {};
    var isOrb = input.strategy === "orb" || input.profile === "forex-orb";
    var wallet = Math.max(10, num(input.wallet, 10000));
    if (isOrb) {
      var od = Object.assign({}, ORB_DEFAULTS);
      var ops = input.profileSettings || {};
      ["band_candle_minutes", "band_candles", "stop_mode", "stop_atr", "atr_period", "exit_mode", "max_band_atr", "slippage"].forEach(function (k) {
        if (ops[k] != null) od[k] = ops[k];
      });
      od.starting_balance = wallet;
      od.risk_pct = riskFraction(input, ORB_DEFAULTS.risk_pct);
      od.fee = 0;
      od.leverage = Math.max(1, num(input.leverage, 1));
      od.leverage_max = Math.max(od.leverage, num(input.leverageMax, od.leverage));
      return normalise(od, true);
    }
    var d = trendDefaults(input.profile || input.market);
    var ps = input.profileSettings || {};
    var raw = {
      entry_ma: ps.ma_period != null ? ps.ma_period : (ps.entry_ma != null ? ps.entry_ma : d.entry_ma),
      exit_ma: ps.exit_ma != null ? ps.exit_ma : d.exit_ma,
      entry_type: ps.entry_type || "breakout",
      breakout: ps.breakout != null ? ps.breakout : d.breakout,
      stop_mode: ps.stop_mode || d.stop_mode,
      stop_value: ps.stop_value != null ? ps.stop_value : d.stop_value,
      atr_period: ps.atr_period != null ? ps.atr_period : d.atr_period,
      slope_lb: ps.slope_lb != null ? ps.slope_lb : d.slope_lb,
      take_profit_r: ps.take_profit_r != null ? ps.take_profit_r : 0,
      risk_pct: riskFraction(input, d.risk_pct),
      fee: seriesFee(input.market || (input.profile === "crypto" || String(input.profile || "").indexOf("crypto") === 0 ? "crypto" : "")),
      slippage: slippageFor(input, ps, false),
      starting_balance: wallet,
      volume_gate: input.strategyId === "trend-volume-gated",
      volume_lookback: ps.volume_lookback != null ? ps.volume_lookback : 20,
      volume_factor: ps.volume_factor != null ? ps.volume_factor : 1.2,
      volume_direction: ps.volume_direction != null ? !!ps.volume_direction : false
    };
    return normalise(raw, false);
  }

  /* Effective profile settings from a dashboard bot snapshot, including any
     auto-assigned overrides. Missing snapshot fields fall back to the profile
     defaults and are then overridden by the saved auto-tune values. */
  function profileSettingsForBot(bot) {
    var st = (bot && bot.settings) || {};
    var isOrb = isOrbBot(bot);
    var auto = (bot && bot.auto_tune) || st.auto_tune || {};
    var assigned = auto.assigned || {};
    if (isOrb) {
      var od = Object.assign({}, ORB_DEFAULTS);
      ["band_candle_minutes", "band_candles", "stop_mode", "stop_atr", "atr_period", "exit_mode", "max_band_atr"].forEach(function (k) {
        if (st[k] != null) od[k] = st[k];
      });
      if (st.profile_slippage != null) od.slippage = st.profile_slippage;
      Object.keys(assigned).forEach(function (k) { od[k] = assigned[k]; });
      return od;
    }
    var d = trendDefaults((bot && bot.profile) || (bot && bot.market) || "crypto");
    var ps = {
      ma_period: d.entry_ma, exit_ma: d.exit_ma, breakout: d.breakout,
      stop_mode: d.stop_mode, stop_value: d.stop_value, atr_period: d.atr_period, slope_lb: d.slope_lb,
      entry_type: "breakout", take_profit_r: 0
    };
    ["ma_period", "exit_ma", "breakout", "stop_mode", "stop_value", "atr_period", "slope_lb", "entry_type", "take_profit_r"].forEach(function (k) {
      if (st[k] != null) ps[k] = st[k];
    });
    ["volume_gate", "volume_lookback", "volume_factor", "volume_direction"].forEach(function (k) {
      if (st[k] != null) ps[k] = st[k];
    });
    Object.keys(assigned).forEach(function (k) { ps[k] = assigned[k]; });
    return ps;
  }

  /* Find exact history series ids for every symbol on the requested timeframe. */
  function seriesIdsFor(index, opts) {
    opts = opts || {};
    var series = (index && index.series) || {};
    var symbols = (opts.symbols || []).slice();
    if (!symbols.length) return { ok: false, missing: ["(no asset)"], ids: [] };
    var ids = [], missing = [], start = null, end = null;
    symbols.forEach(function (sym) {
      var found = null;
      Object.keys(series).forEach(function (sid) {
        var m = series[sid];
        if (found || !m) return;
        if (m.symbol === sym && m.tf === opts.timeframe && (!opts.market || m.market === opts.market)) found = { id: sid, meta: m };
      });
      if (!found) { missing.push(sym); return; }
      ids.push(found.id);
      var s = num(found.meta.start_ts, null), e = num(found.meta.end_ts, null);
      if (s != null) start = start == null ? s : Math.max(start, s);
      if (e != null) end = end == null ? e : Math.min(end, e);
    });
    if (missing.length) return { ok: false, missing: missing, ids: [] };
    if (start == null || end == null || start >= end) {
      return { ok: false, missing: [], ids: [], reason: "history range is empty" };
    }
    return { ok: true, ids: ids, startTs: start, endTs: end };
  }

  function stopText(mode, value, atrPeriod) {
    if (mode === "pct") {
      var pct = Number(value) * 100;
      return (pct % 1 ? pct.toFixed(2).replace(/0+$/, "").replace(/\.$/, "") : String(pct)) + "% below entry";
    }
    if (mode === "band") return "other side of the band";
    return Number(value) + " x ATR(" + (atrPeriod != null ? atrPeriod : 14) + ")";
  }

  /* Only rule fields are assigned. Risk, fee and slippage stay the owner's
     values; the search tests equal or more expensive costs and never raises risk. */
  function profileOverridesFromCandidate(base, cand, isOrb, strategyId) {
    base = normalise(base, isOrb);
    cand = normalise(cand, isOrb);
    var out = {};
    if (isOrb) {
      if (cand.band_candle_minutes !== base.band_candle_minutes) out.band_candle_minutes = cand.band_candle_minutes;
      if (cand.stop_mode !== base.stop_mode || cand.stop_atr !== base.stop_atr) {
        out.stop_mode = cand.stop_mode;
        out.stop_atr = cand.stop_atr;
      }
      if (cand.atr_period !== base.atr_period) out.atr_period = cand.atr_period;
      if (cand.exit_mode !== base.exit_mode) out.exit_mode = cand.exit_mode;
      if (cand.max_band_atr !== base.max_band_atr) out.max_band_atr = cand.max_band_atr;
    } else {
      if (cand.entry_ma !== base.entry_ma) out.ma_period = cand.entry_ma;
      if (cand.exit_ma !== base.exit_ma) out.exit_ma = cand.exit_ma;
      if ((cand.entry_type || "breakout") !== (base.entry_type || "breakout")) out.entry_type = cand.entry_type || "breakout";
      if (cand.breakout !== base.breakout) out.breakout = cand.breakout;
      if (Number(cand.take_profit_r || 0) !== Number(base.take_profit_r || 0)) out.take_profit_r = Number(cand.take_profit_r || 0);
      if (cand.stop_mode !== base.stop_mode || cand.stop_value !== base.stop_value) {
        out.stop_mode = cand.stop_mode;
        out.stop_value = cand.stop_value;
      }
      if (cand.atr_period !== base.atr_period) out.atr_period = cand.atr_period;
      if (cand.slope_lb !== base.slope_lb) out.slope_lb = cand.slope_lb;
      if (strategyId === "trend-volume-gated" || cand.volume_gate || base.volume_gate) {
        if (!!cand.volume_gate !== !!base.volume_gate) out.volume_gate = !!cand.volume_gate;
        if (cand.volume_lookback !== base.volume_lookback) out.volume_lookback = cand.volume_lookback;
        if (cand.volume_factor !== base.volume_factor) out.volume_factor = cand.volume_factor;
        if (!!cand.volume_direction !== !!base.volume_direction) out.volume_direction = !!cand.volume_direction;
      }
    }
    return out;
  }

  function describeAssigned(assigned, settings, isOrb) {
    assigned = assigned || {};
    settings = settings || {};
    var parts = [];
    if (isOrb) {
      if (assigned.band_candle_minutes != null) parts.push("Band candle " + assigned.band_candle_minutes + "m");
      var hasStop = assigned.stop_mode != null || assigned.stop_atr != null;
      var atrVal = assigned.atr_period != null ? assigned.atr_period : (hasStop && settings.atr_period != null ? settings.atr_period : null);
      if (atrVal != null) parts.push("ATR period " + atrVal);
      if (hasStop) {
        var sm = assigned.stop_mode != null ? assigned.stop_mode : (settings.stop_mode || "atr");
        if (sm === "band") parts.push("Stop other side of the band");
        else parts.push("Stop " + Number(assigned.stop_atr != null ? assigned.stop_atr : settings.stop_atr) + " x ATR");
      }
      if (assigned.exit_mode != null) parts.push("Exit " + assigned.exit_mode);
      if (assigned.max_band_atr != null) parts.push("Max band width " + assigned.max_band_atr + " ATR");
    } else {
      if (assigned.ma_period != null) parts.push("Fast average " + assigned.ma_period + " bars");
      if (assigned.exit_ma != null) parts.push("Slow average " + assigned.exit_ma + " bars");
      if (assigned.breakout != null) parts.push("Entry lookback " + assigned.breakout + " bars");
      if (assigned.stop_mode != null || assigned.stop_value != null) {
        var mode = assigned.stop_mode != null ? assigned.stop_mode : (settings.stop_mode || "atr");
        var val = assigned.stop_value != null ? assigned.stop_value : settings.stop_value;
        parts.push("Stop " + stopText(mode, val, assigned.atr_period != null ? assigned.atr_period : settings.atr_period));
      }
      if (assigned.atr_period != null) parts.push("ATR period " + assigned.atr_period);
      if (assigned.slope_lb != null) parts.push("Slope lookback " + assigned.slope_lb + " bars");
      if (assigned.volume_gate != null) parts.push(assigned.volume_gate ? "Volume gate on" : "Volume gate off");
      if (assigned.volume_lookback != null) parts.push("Volume average " + assigned.volume_lookback + " bars");
      if (assigned.volume_factor != null) parts.push("Volume factor " + assigned.volume_factor);
      if (assigned.volume_direction != null) parts.push("Volume direction " + (assigned.volume_direction ? "on" : "off"));
    }
    return parts.join(", ");
  }

  function keptOutcome(summary) {
    return { action: "kept", summary: summary || MIN_KEPT, assigned: {}, changes: [], verdict: "keep" };
  }
  function skippedOutcome(summary) {
    return { action: "skipped", summary: summary || "The search was skipped, so your values were used.", assigned: {}, changes: [], verdict: "skip" };
  }
  function noHistoryOutcome(missing, timeframe) {
    var names = Array.isArray(missing) ? missing.join(", ") : String(missing || "this asset");
    return skippedOutcome("No history file for " + names + " on " + timeframe + ", so the search was skipped and your values were used.");
  }
  function failedOutcome(reason) {
    return {
      action: "failed",
      summary: "The search did not finish (" + String(reason || "error") + "), so your values were used.",
      assigned: {}, changes: [], verdict: "error"
    };
  }

  /* Pure assign-or-keep decision from a BTSearch.runSearch result. */
  function decideAssignment(search, opts) {
    opts = opts || {};
    var isOrb = !!opts.isOrb;
    var rows = (search && search.rows) || [];
    if (!rows.length || rows.length < 2 || !rows[0]) return keptOutcome();
    var baseRow = rows[0];
    var base = normalise(baseRow.settings || opts.baseSettings || {}, isOrb);
    var kind = (search.verdict && search.verdict.kind) || "";
    if (kind === "insufficient") return keptOutcome("Kept your settings: not enough unseen trades to judge.");
    if (kind !== "beat" || !search.challenger) return keptOutcome();
    var challenger = search.challenger;
    var candRow = null;
    for (var i = 1; i < rows.length; i++) {
      if (BTSearch && BTSearch.settingsKey(rows[i].settings, isOrb) === challenger) { candRow = rows[i]; break; }
    }
    if (!candRow) return keptOutcome();
    var cand = normalise(candRow.settings || {}, isOrb);
    // Conservative guard: never raise risk or lower modelled fee/slippage.
    if (cand.risk_pct > base.risk_pct + 1e-12 || cand.fee < base.fee - 1e-12 || cand.slippage < base.slippage - 1e-12) {
      return keptOutcome();
    }
    if (!BTSearch || !BTSearch.beatsOnUnseen(candRow.test, baseRow.test).beat) return keptOutcome();
    // A candidate must also pass every walk-forward unseen slice and beat the
    // current settings across them, not only on the holdout block. Older fake
    // rows without folds skip this check.
    if (candRow.slices && candRow.slices.length && candRow.slices.some(function (s) { return !s || s.reject; })) {
      return keptOutcome();
    }
    if (candRow.folds && baseRow.folds && !BTSearch.beatsOnUnseen(candRow.folds, baseRow.folds).beat) {
      return keptOutcome();
    }
    if (BTSearch.settingsKey(cand, isOrb) === BTSearch.settingsKey(base, isOrb)) return keptOutcome();
    var assigned = profileOverridesFromCandidate(base, cand, isOrb, opts.strategyId);
    if (!Object.keys(assigned).length) return keptOutcome();
    var text = describeAssigned(assigned, cand, isOrb);
    return {
      action: "assigned",
      summary: "Assigned tuned settings: " + text,
      assigned: assigned,
      changes: BTSearch.diffSettings(base, cand, isOrb, opts.strategyId),
      verdict: kind || "beat",
      settings: cand,
      baseSettings: base,
      tried: search.tried != null ? search.tried : ((search.candidates && search.candidates.length) || 0),
      split: search.split || null,
      periods: search.periods || null
    };
  }

  function runSearchAndDecide(opts) {
    if (!BTSearch || !BTSearch.runSearch) throw new Error("search module is not loaded");
    var result = BTSearch.runSearch({
      series: opts.series, baseSettings: opts.baseSettings, isOrb: !!opts.isOrb,
      startTs: opts.startTs, endTs: opts.endTs, frac: opts.frac,
      maxCandidates: opts.maxCandidates, validateTop: opts.validateTop, simulate: opts.simulate,
      strategyId: opts.strategyId || null
    });
    return decideAssignment(result, { baseSettings: opts.baseSettings, isOrb: !!opts.isOrb, strategyId: opts.strategyId || null });
  }

  /* Async helper used around the background worker; resolves to a failed
     outcome after timeoutMs instead of rejecting or hanging. */
  function runWithTimeout(work, timeoutMs) {
    return new Promise(function (resolve) {
      var done = false;
      var timer = setTimeout(function () {
        if (done) return;
        done = true;
        resolve(failedOutcome("timed out"));
      }, Math.max(1, num(timeoutMs, 30000)));
      Promise.resolve().then(work).then(function (res) {
        if (done) return;
        done = true; clearTimeout(timer); resolve(res);
      }, function (err) {
        if (done) return;
        done = true; clearTimeout(timer);
        resolve(failedOutcome(err && err.message ? err.message : "error"));
      });
    });
  }

  function recordForCreate(outcome, nowIso) {
    return {
      source: "dashboard-auto-tune",
      at: nowIso || new Date().toISOString().slice(0, 19) + "Z",
      action: outcome && outcome.action || "skipped",
      summary: outcome && outcome.summary || MIN_KEPT,
      assigned: (outcome && outcome.action === "assigned" && outcome.assigned) ? outcome.assigned : {},
      verdict: (outcome && outcome.verdict) || ""
    };
  }
  function recordForEdit(existing, outcome, nowIso) {
    var oldAssigned = (existing && existing.assigned) || {};
    var assigned = oldAssigned;
    if (outcome && outcome.action === "assigned") {
      assigned = Object.assign({}, oldAssigned, outcome.assigned || {});
    }
    return {
      source: "dashboard-auto-tune",
      at: nowIso || new Date().toISOString().slice(0, 19) + "Z",
      action: outcome && outcome.action || "skipped",
      summary: outcome && outcome.summary || MIN_KEPT,
      assigned: assigned,
      verdict: (outcome && outcome.verdict) || ""
    };
  }

  var API = {
    DEFAULT_SLIPPAGE: DEFAULT_SLIPPAGE,
    FEE: FEE,
    FEE_BY_SOURCE: FEE_BY_SOURCE,
    FEE_LABELS: FEE_LABELS,
    feeForSource: feeForSource,
    seriesFee: seriesFee,
    TREND_DEFAULTS: TREND_DEFAULTS,
    PROFILE_DEFAULTS: PROFILE_DEFAULTS,
    ORB_DEFAULTS: ORB_DEFAULTS,
    buildSearchSettings: buildSearchSettings,
    profileSettingsForBot: profileSettingsForBot,
    seriesIdsFor: seriesIdsFor,
    profileOverridesFromCandidate: profileOverridesFromCandidate,
    describeAssigned: describeAssigned,
    decideAssignment: decideAssignment,
    runSearchAndDecide: runSearchAndDecide,
    runWithTimeout: runWithTimeout,
    keptOutcome: keptOutcome,
    skippedOutcome: skippedOutcome,
    noHistoryOutcome: noHistoryOutcome,
    failedOutcome: failedOutcome,
    recordForCreate: recordForCreate,
    recordForEdit: recordForEdit,
    normalise: normalise
  };
  global.AutoTune = API;
  if (typeof module !== "undefined" && module.exports) { module.exports = API; }
})(typeof window !== "undefined" ? window : globalThis);
