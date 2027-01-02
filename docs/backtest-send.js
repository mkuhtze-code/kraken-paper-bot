/* Send winning backtest settings to a live paper bot. Pure functions only:
   no DOM, fetch or GitHub calls. The page code in docs/backtest.js does the
   network write with the owner's GitHub token.

   Safety:
   - only trend settings go to trend bots, ORB settings go to ORB bots,
     and the market and timeframe must match the backtest run;
   - day-trade bots and crypto-day-median are never offered or changed;
   - risk, fee and slippage are never loosened. If the winning set would
     loosen them, the bot keeps its current values and the plan says so.
*/
(function (global) {
  "use strict";
  var AutoTune = global.AutoTune;
  if (!AutoTune && typeof require === "function") { try { AutoTune = require("./auto-tune.js"); } catch (e) {} }
  var BT = global.BT;
  if (!BT && typeof require === "function") { try { BT = require("./backtest-engine.js"); } catch (e) {} }
  var BTSearch = global.BTSearch;
  if (!BTSearch && typeof require === "function") { try { BTSearch = require("./backtest-search.js"); } catch (e) {} }

  var TOKEN_KEY = "paperbot_github_token";
  var MISSING_TOKEN_MESSAGE = "Save the GitHub token on the dashboard first. Open the dashboard Settings page, paste the token, and press Save token.";
  var PROTECTED_ID = "crypto-day-median";
  var PROTECTED_PROFILE = "crypto-daytrade-median";
  var SLIPPAGE_BY_SYMBOL_BPS = { "BTC/USD": 0.30, "ETH/USD": 0.75, "XRP/USD": 1.55, "SOL/USD": 1.32 };
  var DEFAULT_SLIPPAGE = 0.000155;
  var TREND_FEE = 0.0010;
  var FEE_BY_SOURCE = { kraken: 0.0080, coinbase: 0.0060, binance: 0.0010, bybit: 0.0010 };
  var FEE_LABELS = {
    kraken: "Kraken Pro spot Tier 1 0.40% maker / 0.80% taker",
    coinbase: "Coinbase Exchange 0.40% maker / 0.60% taker",
    binance: "Binance / Bybit spot Regular User 0.10% maker / 0.10% taker"
  };
  // The fee a bot actually pays must match the exchange its prices come from.
  function botFee(bot, isOrb) {
    if (isOrb) { return 0; }
    var st = (bot && bot.settings) || {};
    var ds = String((bot && bot.data_source) || st.data_source || "").toLowerCase();
    if (FEE_BY_SOURCE[ds] != null) { return FEE_BY_SOURCE[ds]; }
    if (st.taker_fee_pct != null && isFinite(Number(st.taker_fee_pct))) {
      return Number(st.taker_fee_pct) / 100;
    }
    var label = String((bot && bot.fee_source) || st.fee_source || (bot && bot.fee_model) || "").toLowerCase();
    if (label.indexOf("kraken") >= 0) { return FEE_BY_SOURCE.kraken; }
    if (label.indexOf("coinbase") >= 0) { return FEE_BY_SOURCE.coinbase; }
    return TREND_FEE;
  }

  function num(v, fallback) {
    var n = Number(v);
    return isFinite(n) ? n : fallback;
  }
  function pctText(v) {
    var p = Number(v) * 100;
    if (!isFinite(p)) { return "n/a"; }
    var s = p.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
    return (s === "" ? "0" : s) + "%";
  }
  function botStrategy(bot) {
    if (!bot) { return ""; }
    if (bot.strategy) { return String(bot.strategy); }
    var prof = String(bot.profile || "");
    if (prof === "forex-orb") { return "orb"; }
    if (prof.indexOf("crypto-daytrade") === 0) { return "daytrade"; }
    return "trend";
  }
  function botTimeframe(bot) {
    if (!bot) { return ""; }
    return String(bot.timeframe || (bot.settings && bot.settings.timeframe) || "");
  }
  function botMarket(bot) { return bot && bot.market ? String(bot.market) : ""; }
  function botSymbols(bot) {
    if (!bot) { return []; }
    if (Array.isArray(bot.symbols)) { return bot.symbols.slice(); }
    if (Array.isArray(bot.symbol)) { return bot.symbol.slice(); }
    if (bot.symbol) { return [bot.symbol]; }
    return [];
  }
  function isProtectedBot(bot) {
    if (!bot) { return false; }
    var prof = String(bot.profile || "");
    return bot.id === PROTECTED_ID || prof === PROTECTED_PROFILE || prof.indexOf(PROTECTED_PROFILE) === 0;
  }
  function isDayTradeBot(bot) {
    if (!bot) { return false; }
    var prof = String(bot.profile || "");
    return botStrategy(bot) === "daytrade" || prof.indexOf("crypto-daytrade") === 0;
  }

  // Run facts from a backtest instrument (or a caller's plain object).
  function runInfoFromInstrument(inst) {
    if (!inst) { return null; }
    var isOrb = inst.strategy === "orb" || inst.profile === "forex-orb";
    return {
      market: String(inst.market || ""),
      timeframe: String(inst.timeframe || ""),
      strategy: isOrb ? "orb" : String(inst.strategy || "trend"),
      isOrb: isOrb,
      symbols: (inst.symbols || []).slice(),
      instrumentId: inst.id || "",
      profile: inst.profile || ""
    };
  }

  function displayBot(bot) {
    return {
      id: bot.id || "",
      name: bot.name || bot.id || "Bot",
      symbols: botSymbols(bot),
      timeframe: botTimeframe(bot),
      profile: bot.profile || "",
      strategy: botStrategy(bot),
      market: botMarket(bot),
      enabled: !!bot.enabled
    };
  }

  // Only offer bots whose rule type, market and timeframe match the run.
  // Day-trade bots and the protected fixed test are never offered.
  function eligibleBots(bots, run) {
    var list = Array.isArray(bots) ? bots : [];
    if (!run) { return []; }
    var want = (run.isOrb || run.strategy === "orb") ? "orb" : "trend";
    if (run.strategy === "daytrade" || run.strategy === "day") { return []; }
    return list.filter(function (bot) {
      if (!bot) { return false; }
      if (isProtectedBot(bot) || isDayTradeBot(bot)) { return false; }
      var s = botStrategy(bot);
      if (s !== want) { return false; }
      if (botMarket(bot) !== String(run.market || "")) { return false; }
      if (botTimeframe(bot) !== String(run.timeframe || "")) { return false; }
      return true;
    }).map(displayBot);
  }

  // The bot's current effective risk, fee and slippage in search units.
  function botCostBaseline(bot, isOrb) {
    var st = (bot && bot.settings) || {};
    var wallet = num(bot && bot.wallet, null);
    if (wallet === null || wallet <= 0) { wallet = num(bot && bot.starting_balance, null); }
    if (wallet === null || wallet <= 0) { wallet = num(st.starting_balance, 10000); }
    wallet = Math.max(1, wallet);
    var riskMode = (bot && bot.risk_mode) || st.risk_mode || "pct";
    var riskValue = bot && bot.risk_value != null ? Number(bot.risk_value)
      : (st.risk_value != null ? Number(st.risk_value) : (st.risk_pct != null ? Number(st.risk_pct) / 100 : null));
    if (riskValue === null || !isFinite(riskValue) || riskValue <= 0) {
      riskValue = riskMode === "usd" ? 250 : 0.01;
    }
    var risk = riskMode === "usd" ? riskValue / wallet : riskValue;
    if (!isFinite(risk) || risk <= 0) { risk = 0.01; }
    var fee = botFee(bot, isOrb);
    var slippage;
    if (isOrb) {
      var ps = AutoTune && AutoTune.profileSettingsForBot ? AutoTune.profileSettingsForBot(bot) : {};
      slippage = num(ps && ps.slippage, (AutoTune && AutoTune.ORB_DEFAULTS && AutoTune.ORB_DEFAULTS.slippage) || 0.0005);
    } else {
      var slipMode = (bot && bot.slippage_mode) || st.slippage_mode || "measured";
      if (slipMode === "measured") {
        var map = st.slippage_by_symbol_bps || SLIPPAGE_BY_SYMBOL_BPS;
        var syms = botSymbols(bot);
        var worst = 0;
        if (syms.length) {
          syms.forEach(function (sym) {
            var bps = map && map[sym] != null ? Number(map[sym]) : 1.55;
            if (bps > worst) { worst = bps; }
          });
        }
        slippage = worst > 0 ? worst / 10000 : DEFAULT_SLIPPAGE;
      } else {
        slippage = DEFAULT_SLIPPAGE;
      }
    }
    return {
      wallet: wallet, risk_mode: riskMode, risk_value: riskValue,
      risk_pct: risk, fee: fee, slippage: slippage
    };
  }

  function engineBaseFromBot(bot, isOrb, baseline) {
    if (isOrb) {
      var ps = AutoTune.profileSettingsForBot(bot);
      var raw = Object.assign({}, AutoTune.ORB_DEFAULTS, ps);
      raw.risk_pct = baseline.risk_pct;
      raw.slippage = baseline.slippage;
      raw.starting_balance = baseline.wallet;
      return BT.normaliseOrbParams(raw);
    }
    var tps = AutoTune.profileSettingsForBot(bot);
    return BT.normaliseParams({
      entry_ma: tps.ma_period,
      exit_ma: tps.exit_ma,
      breakout: tps.breakout,
      slope_lb: tps.slope_lb,
      atr_period: tps.atr_period,
      stop_mode: tps.stop_mode,
      stop_value: tps.stop_value,
      risk_pct: baseline.risk_pct,
      fee: baseline.fee,
      slippage: baseline.slippage,
      starting_balance: baseline.wallet
    });
  }

  // Plan a send. Returns ok:false for blocked bots or no change, and ok:true
  // with the exact overrides, changed fields, safety notes and auto_tune record.
  function planSend(bot, candidateSettings, opts) {
    opts = opts || {};
    var isOrb = !!opts.isOrb;
    if (!bot) {
      return { ok: false, action: "blocked", reason: "No bot was selected.", costNotes: [], changes: [], changedText: "" };
    }
    if (isProtectedBot(bot)) {
      return { ok: false, action: "blocked", reason: "This fixed paper test cannot be changed from the backtest page.", costNotes: [], changes: [], changedText: "" };
    }
    if (isDayTradeBot(bot)) {
      return { ok: false, action: "blocked", reason: "Day-trade bots cannot take backtest settings.", costNotes: [], changes: [], changedText: "" };
    }
    var botS = botStrategy(bot);
    if ((isOrb && botS !== "orb") || (!isOrb && botS !== "trend")) {
      return { ok: false, action: "blocked", reason: "These settings do not fit this bot's rule type.", costNotes: [], changes: [], changedText: "" };
    }
    if (opts.run) {
      var run = opts.run;
      var want = (run.isOrb || run.strategy === "orb") ? "orb" : "trend";
      if (botS !== want || botMarket(bot) !== String(run.market || "") || botTimeframe(bot) !== String(run.timeframe || "")) {
        return { ok: false, action: "blocked", reason: "This bot's market, timeframe or rule type does not match this backtest run.", costNotes: [], changes: [], changedText: "" };
      }
    }
    var baseline = botCostBaseline(bot, isOrb);
    var base = engineBaseFromBot(bot, isOrb, baseline);
    var cand = isOrb ? BT.normaliseOrbParams(candidateSettings || {}) : BT.normaliseParams(candidateSettings || {});
    var overrides = AutoTune.profileOverridesFromCandidate(base, cand, isOrb);

    // Safety: never loosen risk, fee or slippage. The bot keeps its own values.
    var costNotes = [];
    if (cand.risk_pct > baseline.risk_pct + 1e-12) {
      costNotes.push("Kept the bot's risk per trade (" + pctText(baseline.risk_pct) + "): the backtest setting would raise it to " + pctText(cand.risk_pct) + ".");
    }
    if (cand.fee < baseline.fee - 1e-12) {
      costNotes.push("Kept the bot's fee per fill (" + pctText(baseline.fee) + "): the backtest setting would make it cheaper (" + pctText(cand.fee) + ").");
    }
    if (cand.slippage < baseline.slippage - 1e-12) {
      costNotes.push("Kept the bot's slippage per fill (" + pctText(baseline.slippage) + "): the backtest setting would make it cheaper (" + pctText(cand.slippage) + ").");
    }

    var changed = BTSearch.diffSettings(base, cand, isOrb).filter(function (c) {
      return c.key !== "risk" && c.key !== "fee" && c.key !== "slip";
    });
    var changedText = BTSearch.changesText(changed);

    if (!Object.keys(overrides).length) {
      return {
        ok: false, action: "same", botId: bot.id, botName: bot.name || bot.id,
        reason: "These settings already match " + (bot.name || bot.id) + ". Nothing was written.",
        overrides: {}, assigned: (bot.auto_tune && bot.auto_tune.assigned) || {},
        changes: [], changedText: "No rule changes", costNotes: costNotes,
        baseline: baseline, baseSettings: base, candidateSettings: cand
      };
    }

    var oldAssigned = (bot.auto_tune && bot.auto_tune.assigned && typeof bot.auto_tune.assigned === "object") ? bot.auto_tune.assigned : {};
    var assigned = Object.assign({}, oldAssigned, overrides);
    var assignedText = AutoTune.describeAssigned(overrides, cand, isOrb) || changedText;
    var nowIso = opts.nowIso || (new Date().toISOString().slice(0, 19) + "Z");
    var summary = "Sent from backtest: " + assignedText + ".";
    if (opts.searchSummary) {
      var searchText = String(opts.searchSummary).trim();
      summary += " Search: " + searchText + (/[.!?]$/.test(searchText) ? "" : ".");
    }
    var tail = costNotes.length ? " " + costNotes.join(" ") : "";
    if ((summary + tail).length > 400) {
      // Keep the assigned settings and the search summary; shorten only the tail.
      var room = Math.max(0, 400 - summary.length - 1);
      tail = room > 8 ? " " + tail.slice(1, room - 2).replace(/[ ,.]+$/, "") + "..." : "";
    }
    summary += tail;
    var record = {
      source: "backtest-to-bot",
      at: nowIso,
      action: "assigned",
      summary: summary,
      assigned: assigned,
      verdict: String(opts.verdict || (opts.searchSummary ? "backtest-search" : "backtest"))
    };
    return {
      ok: true, action: "assigned",
      botId: bot.id, botName: bot.name || bot.id,
      overrides: overrides, assigned: assigned, assignedText: assignedText,
      changes: changed, changedText: changedText,
      costNotes: costNotes, summary: summary, record: record,
      baseline: baseline, baseSettings: base, candidateSettings: cand
    };
  }

  // Pure apply step for tests and a last safety guard before a write.
  function applyPlanToDoc(doc, botId, plan) {
    if (!doc || !Array.isArray(doc.bots)) { return { ok: false, reason: "Bot registry is missing." }; }
    if (!plan || !plan.ok || !plan.record) { return { ok: false, reason: "Nothing to write." }; }
    var idx = -1;
    for (var i = 0; i < doc.bots.length; i++) {
      if (doc.bots[i] && doc.bots[i].id === botId) { idx = i; break; }
    }
    if (idx < 0) { return { ok: false, reason: "Bot " + botId + " was not found in data/bots.json." }; }
    var oldBot = doc.bots[idx];
    if (isProtectedBot(oldBot)) { return { ok: false, reason: "This fixed paper test cannot be changed from the backtest page." }; }
    if (isDayTradeBot(oldBot)) { return { ok: false, reason: "Day-trade bots cannot take backtest settings." }; }
    var newBot = Object.assign({}, oldBot, { auto_tune: plan.record });
    var bots = doc.bots.slice();
    bots[idx] = newBot;
    var newDoc = Object.assign({}, doc, { bots: bots });
    return { ok: true, doc: newDoc, bot: newBot, record: plan.record };
  }

  // Exact lines for the confirm panel: the rule fields written to auto_tune.assigned.
  function assignmentLines(plan) {
    if (!plan || !plan.ok) { return []; }
    var lines = [];
    Object.keys(plan.overrides || {}).sort().forEach(function (k) {
      lines.push(k + ": " + plan.overrides[k]);
    });
    return lines;
  }

  var API = {
    TOKEN_KEY: TOKEN_KEY,
    MISSING_TOKEN_MESSAGE: MISSING_TOKEN_MESSAGE,
    PROTECTED_ID: PROTECTED_ID,
    PROTECTED_PROFILE: PROTECTED_PROFILE,
    botStrategy: botStrategy,
    botTimeframe: botTimeframe,
    botMarket: botMarket,
    botSymbols: botSymbols,
    isProtectedBot: isProtectedBot,
    isDayTradeBot: isDayTradeBot,
    runInfoFromInstrument: runInfoFromInstrument,
    displayBot: displayBot,
    eligibleBots: eligibleBots,
    botCostBaseline: botCostBaseline,
    botFee: botFee,
    FEE_BY_SOURCE: FEE_BY_SOURCE,
    FEE_LABELS: FEE_LABELS,
    planSend: planSend,
    applyPlanToDoc: applyPlanToDoc,
    assignmentLines: assignmentLines,
    pctText: pctText
  };
  global.BacktestSend = API;
  if (typeof module !== "undefined" && module.exports) { module.exports = API; }
})(typeof window !== "undefined" ? window : globalThis);
