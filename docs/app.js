/* Phone dashboard for the paper-trading bot platform. Read-only: it only fetches JSON. */
(function () {
  "use strict";

  var DATA_URL = "data/dashboard.json";
  var HUNT_URL = "data/edge_hunt/latest.json";
  var $ = function (id) { return document.getElementById(id); };
  var ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  var Agg = window.Aggressiveness || null;
  function aggLevel(level) {
    if (Agg && Agg.normalise) return Agg.normalise(level);
    var s = String(level || "balanced").toLowerCase();
    return s === "conservative" || s === "aggressive" ? s : "balanced";
  }
  function aggApply(level, maxLeverage) {
    if (Agg && Agg.apply) return Agg.apply(level, { max_leverage: maxLeverage });
    var lv = aggLevel(level);
    var cap = Number(maxLeverage);
    if (!isFinite(cap) || cap < 1) cap = 5;
    cap = lv === "aggressive" ? Math.min(2, cap) : Math.min(1, cap);
    var risk = lv === "conservative" ? 0.5 : lv === "aggressive" ? 2 : 1;
    var pause = lv === "conservative" ? 10 : lv === "aggressive" ? 40 : 25;
    var label = lv.charAt(0).toUpperCase() + lv.slice(1);
    return { level: lv, label: label, risk_mode: "pct", risk_pct: risk / 100, risk_pct_100: risk,
      risk_value: risk / 100, leverage: Math.min(lv === "aggressive" ? 2 : 1, cap), leverage_max: cap,
      drawdown_pause_pct: pause,
      summary: label + " \u00b7 " + risk.toFixed(1) + "% risk \u00b7 " + Math.min(lv === "aggressive" ? 2 : 1, cap) + "x leverage \u00b7 pauses at " + pause + "% drawdown" };
  }
  function aggForBot(b) {
    if (Agg && Agg.forBot) return Agg.forBot(b);
    var a = aggApply(b && b.aggressiveness, b && b.leverage_max);
    if (b && b.drawdown_pause_pct != null) a.drawdown_pause_pct = Number(b.drawdown_pause_pct);
    if (b && b.leverage != null) a.leverage = Number(b.leverage);
    return a;
  }
  function applyCreateAggressiveness() {
    var sel = $("new-aggressiveness");
    var a = aggApply(sel ? sel.value : "balanced", 5);
    if ($("new-risk-mode")) $("new-risk-mode").value = "pct";
    if ($("new-risk-value")) $("new-risk-value").value = String(a.risk_pct_100);
    if ($("new-leverage")) $("new-leverage").value = String(a.leverage);
    var note = $("new-aggressiveness-note");
    if (note) note.textContent = a.summary + " The rule pass test is the same at every level.";
    return a;
  }
  function applyEditAggressiveness(botNow) {
    var sel = $("bot-edit-aggressiveness");
    var maxLev = botNow ? Number(botNow.leverage_max || 5) : 5;
    var a = aggApply(sel ? sel.value : "balanced", maxLev);
    if ($("bot-edit-risk-mode")) $("bot-edit-risk-mode").value = "pct";
    if ($("bot-edit-risk-value")) $("bot-edit-risk-value").value = String(a.risk_pct_100);
    if ($("bot-edit-leverage")) $("bot-edit-leverage").value = String(a.leverage);
    var note = $("bot-edit-aggressiveness-note");
    if (note) note.textContent = a.summary + " The rule pass test is the same at every level.";
    return a;
  }

  function esc(text) {
    return String(text == null ? "" : text).replace(/[&<>"']/g, function (c) { return ESC[c]; });
  }
  function usd(value, digits) {
    var n = Number(value);
    if (!isFinite(n)) return "\u2014";
    var d = digits == null ? 2 : digits;
    var sign = n < 0 ? "-" : "";
    return sign + "$" + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function signedUsd(value) {
    var n = Number(value);
    if (!isFinite(n)) return "\u2014";
    return (n > 0 ? "+" : n < 0 ? "-" : "") + "$" + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function pct(value, digits) {
    var n = Number(value);
    if (!isFinite(n)) return "\u2014";
    var d = digits == null ? 2 : digits;
    return (n > 0 ? "+" : n < 0 ? "-" : "") + Math.abs(n).toFixed(d) + "%";
  }
  function tone(value) { return value > 0 ? "up" : value < 0 ? "down" : "flat"; }
  function price(value, market) {
    var n = Number(value);
    if (!isFinite(n)) return "\u2014";
    if (market === "forex") return n.toFixed(5);
    if (Math.abs(n) >= 1) return "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return "$" + n.toFixed(6);
  }
  function qty(value) {
    var n = Number(value);
    if (!isFinite(n)) return "\u2014";
    return n.toLocaleString("en-US", { maximumFractionDigits: 6 });
  }
  function shortTime(isoText) {
    if (!isoText) return "\u2014";
    var d = new Date(isoText);
    if (isNaN(d.getTime())) return esc(isoText);
    return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }
  function ago(tsSeconds) {
    if (!tsSeconds) return "never";
    var sec = Math.max(0, Math.floor(Date.now() / 1000 - tsSeconds));
    if (sec < 45) return "just now";
    var min = Math.floor(sec / 60);
    if (min < 60) return min + (min === 1 ? " minute ago" : " minutes ago");
    var hours = Math.floor(min / 60);
    if (hours < 48) return hours + (hours === 1 ? " hour ago" : " hours ago");
    var days = Math.floor(hours / 24);
    return days + (days === 1 ? " day ago" : " days ago");
  }
  function marketName(m) { return m === "crypto" ? "Crypto" : m === "stock" ? "Stock" : m === "forex" ? "Forex" : String(m || ""); }
  // The last check time is "old" after this many minutes. Kept the same as
  // STALE_AFTER_MINUTES in config.py. The page says the schedule may be
  // delayed; it shows the bot state (ON/PAUSED) on its own line.
  var STALE_MINUTES = 45;
  function hhmm(tsSeconds) {
    if (!tsSeconds) return "\u2014";
    var d = new Date(tsSeconds * 1000);
    if (isNaN(d.getTime())) return "\u2014";
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  function tfName(tf) {
    return tf === "15m" ? "15-minute" : tf === "1h" ? "1-hour" : tf === "4h" ? "4-hour" : tf === "1d" ? "daily" : String(tf || "");
  }
  function tfShort(tf) { return tf === "1d" ? "daily" : String(tf || ""); }
  function durationText(seconds) {
    if (seconds == null) return "No limit";
    var s = Math.max(0, Math.floor(Number(seconds)));
    var d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    if (d > 0) return d + "d " + h + "h";
    if (h > 0) return h + "h " + m + "m";
    return m + "m";
  }
  function capText(b) {
    if (b.loss_cap_usd == null) return "No cap";
    return usd(b.loss_cap_used_usd || 0) + " of " + usd(b.loss_cap_usd);
  }
  function timeLeftText(b) {
    if (b.duration_days == null) return "No limit";
    if (b.stopped) return "Stopped";
    return durationText(b.time_left_seconds);
  }
  function feeSourceLine(b) {
    var st = b.settings || {};
    var isKraken = String(b.data_source || "").toLowerCase() === "kraken";
    var maker = st.maker_fee_pct == null ? (isKraken ? 0.40 : 0.10) : st.maker_fee_pct;
    var taker = st.taker_fee_pct == null ? (isKraken ? 0.80 : 0.10) : st.taker_fee_pct;
    var slipBps = st.slippage_bps == null ? 1.55 : st.slippage_bps;
    var slipMode = b.slippage_mode || st.slippage_mode || (String(b.market || "").toLowerCase() === "crypto" ? "measured" : "none");
    var model = b.fee_model || (Number(maker).toFixed(2) + "% maker / " + Number(taker).toFixed(2) + "% taker");
    var fallbackSource = isKraken
      ? "Kraken Pro spot Tier 1 0.40% maker / 0.80% taker (kraken.com/pro/fees, read 2026-12-30; docs/DAILY_PROFIT_FEASIBILITY.md Part A)"
      : "Binance / Bybit spot Regular User 0.10% maker / 0.10% taker (docs/DAILY_PROFIT_FEASIBILITY.md, read 2026-12-30)";
    return "Fee model: " + model + " (prices from " + (b.data_source || "the data source") + "). " +
      "Source: " + (b.fee_source || st.fee_source || fallbackSource) +
      ". Slippage: " + (slipMode === "measured" ? Number(slipBps).toFixed(2) + " bps per fill (measured)" : "none (0 bps)") + ". Source: " +
      (b.slippage_source || st.slippage_source || "Measured $10k p90 (docs/EXECUTION_EDGE.md)") + ".";
  }
  function gapText(g) {
    if (!g || !g.end) return "";
    var mins = Math.round(Number(g.minutes != null ? g.minutes : (Number(g.seconds || 0) / 60)));
    var len;
    if (mins < 60) len = mins + (mins === 1 ? " minute" : " minutes");
    else {
      var h = Math.floor(mins / 60), m = mins % 60;
      len = h + (h === 1 ? " hour" : " hours") + (m ? " " + m + " min" : "");
    }
    return "Last gap: " + len + " (to " + shortTime(g.end) + ")";
  }
  function botStateLabel(b) {
    if (b.kill_triggered) return "DEAD (kill floor)";
    if (b.stopped) return b.stop_kind === "auto_pause" ? "AUTO-PAUSED" : "STOPPED";
    if (!b.enabled) return "OFF";
    return b.paused ? "PAUSED" : "ON";
  }
  function homeStateText(d) {
    var bots = d.bots || [];
    var on = 0, paused = 0, off = 0, stopped = 0;
    bots.forEach(function (b) {
      if (b.stopped) { stopped++; } else if (!b.enabled) { off++; } else if (b.paused) { paused++; } else { on++; }
    });
    var text = on + "/" + bots.length + " ON";
    if (paused) text += " \u00b7 " + paused + " paused";
    if (stopped) text += " \u00b7 " + stopped + " stopped";
    if (off) text += " \u00b7 " + off + " off";
    if (d.global_paused) text += " \u00b7 global pause ON";
    return text;
  }
  function botStateText(b) {
    var label = botStateLabel(b);
    if (b.kill_triggered) return label + (b.kill_reason ? " \u00b7 " + b.kill_reason : "");
    if (b.stopped) return label + (b.stop_reason ? " \u00b7 " + b.stop_reason : "");
    return label;
  }

  function gradeClass(g) {
    if (g === "strong") return "grade grade-strong";
    if (g === "weak") return "grade grade-weak";
    if (g === "failing") return "grade grade-failing";
    return "grade grade-ok";
  }
  function winRateInfo(stats) {
    var s = stats || {};
    var n = Number(s.closed_trades != null ? s.closed_trades : (s.trades != null ? s.trades : 0));
    if (!isFinite(n) || n < 0) n = 0;
    var wr = s.win_rate_pct;
    if ((wr == null || !isFinite(Number(wr))) && n > 0 && s.wins != null && isFinite(Number(s.wins))) {
      wr = Number(s.wins) / n * 100;
    }
    var tradeWord = n === 1 ? "trade" : "trades";
    if (n === 0 || wr == null || !isFinite(Number(wr))) {
      return { text: "\u2014 (" + n + " " + tradeWord + ")", n: n, small: false, hasData: false };
    }
    var small = n < 10;
    return { text: Math.round(Number(wr)) + "% (" + n + " " + tradeWord + ")" + (small ? " \u00b7 small sample" : ""),
      n: n, small: small, hasData: true };
  }
  function tradeSource(b) {
    var sc = b && b.scorecard;
    if (sc && sc.trades != null) return { closed_trades: sc.trades, wins: sc.wins, win_rate_pct: sc.win_rate_pct };
    return (b && b.stats) || {};
  }
  function fmtWaitPrice(v) {
    if (v == null || !isFinite(Number(v))) return null;
    var n = Number(v);
    var neg = n < 0;
    n = Math.abs(n);
    var out;
    if (n >= 1000) {
      var parts = n.toFixed(2).split(".");
      parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ",");
      out = parts.join(".");
    } else if (n >= 1) {
      out = n.toFixed(2);
    } else {
      out = n.toFixed(4);
    }
    return (neg ? "-" : "") + out;
  }
  function shortPairName(p) {
    return String(p == null ? "" : p).split("/")[0];
  }
  function waitSegment(m, b) {
    var price = fmtWaitPrice(m.price != null ? m.price : m.close);
    var ma = fmtWaitPrice(m.ma);
    var high = fmtWaitPrice(m.prior_high);
    var low = fmtWaitPrice(m.prior_low);
    var st = b.settings || {};
    var confirm2 = st.day_entry === "confirm2" || b.day_entry === "confirm2";
    var shortOn = (b.strategy || "trend") !== "daytrade" && (b.short_allowed || b.allow_shorts || st.allow_shorts);
    if (shortOn) {
      var longMiss = [];
      var shortMiss = [];
      if (m.above_ma === true) {
        if (m.fresh_high === false) longMiss.push(high != null ? "close is not a fresh high above " + high : "close is not a fresh high");
        if (m.ma_rising === false) longMiss.push("the moving average is not rising");
        if (!longMiss.length) longMiss.push("long signal is ready; waiting for the next candle open");
      } else if (price != null && ma != null) {
        longMiss.push("close " + price + " is not above the " + ma + " average");
      } else {
        longMiss.push("close is not above the moving average");
      }
      if (m.below_ma === true) {
        if (m.fresh_low === false) shortMiss.push(low != null ? "close is not a fresh low below " + low : "close is not a fresh low");
        if (m.ma_falling === false) shortMiss.push("the moving average is not falling");
        if (!shortMiss.length) shortMiss.push("short signal is ready; waiting for the next candle open");
      } else if (price != null && ma != null) {
        shortMiss.push("close " + price + " is not below the " + ma + " average");
      } else {
        shortMiss.push("close is not below the moving average");
      }
      return "No entry: " + longMiss.join("; ") + ". No short: " + shortMiss.join("; ") + ".";
    }
    if (m.above_ma === false) {
      if (price != null && ma != null) return "trend is down: price " + price + " is below the " + ma + " average";
      return "trend is down: price is below the moving average";
    }
    if (m.fresh_high === false) {
      if (high != null) return (confirm2 ? "waiting for 2 closes above " : "waiting for a close above ") + high + " to enter";
      return "waiting for a new high";
    }
    if (m.ma_rising === false) return "waiting for the moving average to turn up";
    return "signal is ready; waiting for the next candle open";
  }
  function waitingInfo(b) {
    if (!b) return "";
    if (b.kill_triggered) return b.kill_reason || "Kill rule: no new entries";
    if (b.stopped) return b.stop_reason ? "Stopped: " + b.stop_reason : "Stopped";
    if (!b.enabled) return "Bot is off";
    if (b.paused) return "Paused";
    var lc = b.last_check;
    if (!lc || !lc.ts) return "No check yet";
    if (!lc.ok) return "Last check had a data error";
    var pos = b.open_positions || [];
    if (pos.length) {
      var anyShort = pos.some(function (p) { return p.side === "short"; });
      var anyLong = pos.some(function (p) { return p.side !== "short"; });
      var label = function (p) {
        var name = shortPairName(p.pair || p.symbol || p);
        return (anyShort && anyLong && p.side === "short") ? name + " (SHORT)" : name;
      };
      if (anyShort && !anyLong) return "In a SHORT trade: " + pos.map(label).join(", ");
      return "In a trade: " + pos.map(label).join(", ");
    }
    var checks = b.market_checks || [];
    if (!checks.length) return "No fresh candle yet";
    if (b.market && b.market !== "crypto") {
      var checkDay = String(lc.time || "").slice(0, 10);
      var stale = checks.some(function (m) { return m.candle_time && String(m.candle_time).slice(0, 10) < checkDay; });
      if (stale) {
        var lastDay = checks.map(function (m) { return String(m.candle_time || "").slice(0, 10); }).sort().pop();
        return "Market is closed: last candle " + lastDay;
      }
    }
    var many = checks.length > 1;
    var parts = checks.map(function (m) {
      var seg = waitSegment(m, b);
      if (many) return shortPairName(m.pair) + ": " + seg;
      return seg.charAt(0).toUpperCase() + seg.slice(1);
    });
    return parts.join("; ");
  }
  function pfValue(v) {
    if (v === "inf") return "inf";
    if (v == null || v === "n/a") return "n/a";
    var n = Number(v);
    return isFinite(n) ? n.toFixed(2) : "n/a";
  }
  function scorecardSummary(d) {
    var box = $("scorecard-summary");
    if (box) {
      var rows = d.scorecards || [];
      box.innerHTML = rows.length ? '<div class="sc-list">' + rows.map(function (s) {
        return '<a class="sc-card" href="#/bot/' + encodeURIComponent(s.id) + '">' +
          '<div class="sc-card-top"><span class="' + gradeClass(s.grade) + '">' + esc(s.grade_label || s.grade || "\u2014") + '</span>' +
          '<span class="sc-name">' + esc(s.name || s.id) + '</span>' +
          '<span class="sc-return ' + tone(s.return_pct) + '">' + pct(s.return_pct) + '</span></div>' +
          '<div class="sc-meta">PF ' + esc(pfValue(s.profit_factor_display != null ? s.profit_factor_display : s.profit_factor)) +
          ' \u00b7 ' + esc(s.trades == null ? 0 : s.trades) + ' trades \u00b7 DD -' + Number(s.max_drawdown_pct || 0).toFixed(2) + '% \u00b7 ' +
          Number(s.days_without_trade || 0).toFixed(1) + 'd no trade</div>' +
          '<div class="sc-reason">' + esc(s.reason || "") + '</div>' +
          (s.fill_rule_note ? '<div class="sc-reason muted">' + esc(s.fill_rule_note) + '</div>' : "") + '</a>';
      }).join("") + '</div>' : '<div class="empty">No scorecards yet. They fill in on the next tick.</div>';
    }
    var rulesBox = $("scorecard-rules");
    if (rulesBox) {
      var r = d.scorecard_rules || {};
      var p = r.pause || {};
      var g = r.grades || {};
      var st = g.strong || {}, wk = g.weak || {};
      rulesBox.innerHTML =
        '<p><b>Auto-pause:</b> drawdown at or above ' + esc(p.drawdown_pct == null ? 25 : p.drawdown_pct) + '% (the existing kill level); ' +
        'loss cap at least ' + esc(p.loss_cap_used_pct == null ? 90 : p.loss_cap_used_pct) + '% used; ' +
        'negative return after at least ' + esc(p.min_trades_for_negative_return == null ? 10 : p.min_trades_for_negative_return) + ' closed trades; or ' +
        'no closed trade for ' + esc(p.days_without_closed_trade == null ? 14 : p.days_without_closed_trade) + ' days or more while enabled.</p>' +
        '<p><b>Failing:</b> any auto-pause rule above is met.</p>' +
        '<p><b>Strong:</b> at least ' + esc(st.min_trades == null ? 10 : st.min_trades) + ' closed trades, return above ' + esc(st.min_return_pct == null ? 0 : st.min_return_pct) + '%, ' +
        'profit factor at least ' + esc(st.min_profit_factor == null ? 1.5 : st.min_profit_factor) + ', and max drawdown at most ' + esc(st.max_drawdown_pct == null ? 10 : st.max_drawdown_pct) + '%.</p>' +
        '<p><b>Weak:</b> return at or below 0% with at least one trade, profit factor below ' + esc(wk.profit_factor_below == null ? 1.25 : wk.profit_factor_below) + ' over 10+ trades, ' +
        'max drawdown at or above ' + esc(wk.max_drawdown_pct == null ? 12 : wk.max_drawdown_pct) + '%, or no closed trade for ' + esc(wk.days_without_closed_trade == null ? 7 : wk.days_without_closed_trade) + ' days or more while enabled.</p>' +
        '<p><b>OK:</b> everything else (for example too few trades to grade). Pre-registered fixed tests get the scorecard but are not auto-paused during the test.</p>';
    }
    var logBox = $("auto-pause-log");
    if (logBox) {
      var logs = d.auto_pauses || [];
      logBox.innerHTML = logs.length ? '<div class="sc-list">' +
        logs.slice().reverse().map(function (p) {
          return '<div class="sc-card"><div class="sc-card-top"><span class="sc-name">' + esc(p.bot || "") + '</span>' +
            '<span class="tag pause">' + esc(p.rule || "") + '</span></div>' +
            '<div class="sc-meta">' + esc((p.time || "").replace("T", " ").replace("Z", "")) + '</div>' +
            '<div class="sc-reason">' + esc(p.reason || "") + ' <span class="muted">' + esc(JSON.stringify(p.numbers || {})) + '</span></div></div>';
        }).join("") + '</div>' : '<div class="muted small">No automatic pauses yet.</div>';
    }
  }
  function renderScorecard(b) {
    var box = $("bot-scorecard-body");
    if (!box) return;
    var s = b.scorecard;
    if (!s) { box.innerHTML = '<div class="empty">The scorecard fills in on the next tick.</div>'; return; }
    var ap = s.auto_pause || {};
    box.innerHTML = '<div class="sc-head"><span class="' + gradeClass(s.grade) + '">' + esc(s.grade_label || s.grade || "\u2014") + '</span>' +
      '<span class="sc-reason">' + esc(s.reason || "") + '</span></div>' +
      '<div class="grid3 sc-nums">' +
      '<div><span class="label">Return after fees and slippage</span><b class="' + tone(s.return_pct) + '">' + pct(s.return_pct) + '</b></div>' +
      '<div><span class="label">Profit factor</span><b>' + esc(pfValue(s.profit_factor_display != null ? s.profit_factor_display : s.profit_factor)) + '</b></div>' +
      '<div><span class="label">Win rate</span><b>' + esc(winRateInfo({ closed_trades: s.trades, wins: s.wins, win_rate_pct: s.win_rate_pct }).text) + '</b></div>' +
      '<div><span class="label">Closed trades</span><b>' + esc(s.trades == null ? 0 : s.trades) + '</b></div>' +
      '<div><span class="label">Trades per week</span><b>' + Number(s.trades_per_week || 0).toFixed(2) + '</b></div>' +
      '<div><span class="label">Max drawdown</span><b>-' + Number(s.max_drawdown_pct || 0).toFixed(2) + '%</b></div>' +
      '<div><span class="label">Fees paid (share of start)</span><b>' + usd(s.fees_usd) + ' (' + Number(s.fees_pct_of_start || 0).toFixed(2) + '%)</b></div>' +
      '<div><span class="label">Slippage paid (share of start)</span><b>' + usd(s.slippage_usd) + ' (' + Number(s.slippage_pct_of_start || 0).toFixed(2) + '%)</b></div>' +
      '<div><span class="label">Days without a closed trade</span><b>' + Number(s.days_without_trade || 0).toFixed(1) + '</b></div>' +
      '</div>' +
      '<p class="reason small">' + (ap.exempt ? "<b>Exempt from auto-pause:</b> this bot is part of a running pre-registered fixed test. " + esc(ap.note || "") :
        (ap.would_pause ? "<b>Auto-pause rule met:</b> " + esc(ap.reason || "") : "No auto-pause rule is met now.")) + '</p>' +
      (s.fill_rule_note ? '<p class="reason small fill-rule-note">' + esc(s.fill_rule_note) + '</p>' : "");
  }

  var MINT = "#2fe3a0", RED = "#ff5c5c";
  var chartState = {};
  var chartArgs = {};
  var RANGE_SECONDS = { "1D": 86400, "1W": 604800, "1M": 2592000 };
  function axisUsd(v) {
    var n = Number(v);
    if (!isFinite(n)) return "";
    var a = Math.abs(n);
    if (a >= 1000) return "$" + (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
    return "$" + n.toFixed(a >= 100 ? 0 : 2);
  }
  function curveTs(p) {
    if (p.ts != null && isFinite(Number(p.ts))) return Number(p.ts);
    var t = Date.parse(p.t);
    return isNaN(t) ? null : t / 1000;
  }
  function chartEndLabel(ts, t) {
    if (ts != null && (Date.now() / 1000 - ts) <= 1200) return "now";
    return shortTime(t);
  }
  function chart(box, startLabel, endLabel, curve, base, key) {
    if (!box) return;
    key = key || box.id || "chart";
    chartArgs[key] = { box: box, startLabel: startLabel, endLabel: endLabel, curve: curve, base: base };
    var st = chartState[key] || (chartState[key] = { range: "All", fill: true, includeBase: false });
    var midLabel = document.getElementById(box.id + "-mid");
    var pts = (curve || []).map(function (p) { return { ts: curveTs(p), t: p.t, e: Number(p.e) }; })
      .filter(function (p) { return p.ts != null && isFinite(p.e); });
    pts.sort(function (a, b) { return a.ts - b.ts; });
    var note = "";
    if (pts.length >= 2 && RANGE_SECONDS[st.range]) {
      var anchor = pts[pts.length - 1].ts;
      var cut = anchor - RANGE_SECONDS[st.range];
      var vis = pts.filter(function (p) { return p.ts >= cut; });
      if (vis.length < 2) { pts = []; note = "Not enough history yet for " + st.range + "."; }
      else { pts = vis; }
    }
    if (pts.length < 2) {
      box.innerHTML = '<div class="chart-empty">' + esc(note || "The equity chart fills in after the next few checks.") + "</div>";
      if (startLabel) startLabel.textContent = "\u2014";
      if (endLabel) endLabel.textContent = "\u2014";
      if (midLabel) midLabel.textContent = "";
      return;
    }
    var W = 360, H = 196, padL = 6, padR = 50, padT = 18, padB = 14;
    var values = pts.map(function (p) { return p.e; });
    var lo = Math.min.apply(null, values);
    var hi = Math.max.apply(null, values);
    var b = Number(base);
    if (st.includeBase && isFinite(b)) { lo = Math.min(lo, b); hi = Math.max(hi, b); }
    if (hi === lo) { var pad = Math.abs(hi) * 0.01 || 1; hi += pad; lo -= pad; }
    var span = hi - lo;
    var plotW = W - padL - padR;
    var plotH = H - padT - padB;
    var x = function (i) { return padL + plotW * (i / (pts.length - 1)); };
    var y = function (v) { return padT + plotH * (1 - (v - lo) / span); };
    var first = values[0];
    var last = values[values.length - 1];
    var color = last >= first ? MINT : RED;
    var xy = pts.map(function (p, i) { return [x(i), y(p.e)]; });
    var line = xy.map(function (c, i) { return (i ? "L" : "M") + c[0].toFixed(1) + " " + c[1].toFixed(1); }).join(" ");
    var bottom = (padT + plotH).toFixed(1);
    var area = line + " L" + xy[xy.length - 1][0].toFixed(1) + " " + bottom + " L" + xy[0][0].toFixed(1) + " " + bottom + " Z";
    var gid = "g" + key.replace(/[^a-zA-Z0-9]/g, "");
    var svg = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Equity curve">' +
      "<defs><linearGradient id=\"" + gid + '" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0%" stop-color="' + color + '" stop-opacity="0.34"/>' +
      '<stop offset="62%" stop-color="' + color + '" stop-opacity="0.08"/>' +
      '<stop offset="100%" stop-color="#000000" stop-opacity="0"/>' +
      "</linearGradient></defs>";
    var levels = 4;
    for (var li = 0; li < levels; li++) {
      var lv = lo + (span * li) / (levels - 1);
      var ly = y(lv).toFixed(1);
      svg += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + ly + '" y2="' + ly + '" stroke="#23262b" stroke-width="1" stroke-dasharray="1 4" stroke-linecap="round"/>' +
        '<text x="' + (W - padR + 7) + '" y="' + (Number(ly) + 3).toFixed(1) + '" fill="#636871" font-size="9.5" font-family="system-ui, -apple-system, sans-serif">' + esc(axisUsd(lv)) + "</text>";
    }
    if (st.fill) svg += '<path d="' + area + '" fill="url(#' + gid + ')"/>';
    svg += '<path d="' + line + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>';
    var lx = xy[xy.length - 1][0], ly2 = xy[xy.length - 1][1];
    svg += '<circle cx="' + lx.toFixed(1) + '" cy="' + ly2.toFixed(1) + '" r="7" fill="' + color + '" opacity="0.18"/>' +
      '<circle cx="' + lx.toFixed(1) + '" cy="' + ly2.toFixed(1) + '" r="3.4" fill="' + color + '" stroke="#000" stroke-width="1.5"/>';
    var lab = usd(last, 2);
    var labW = lab.length * 5.6 + 10;
    var labX = Math.max(padL, lx - labW - 8);
    var labY = Math.min(padT + plotH - 12, Math.max(2, ly2 - 22));
    svg += '<rect x="' + labX.toFixed(1) + '" y="' + labY.toFixed(1) + '" width="' + labW.toFixed(1) + '" height="15" rx="4" fill="#191c21"/>' +
      '<text x="' + (labX + labW / 2).toFixed(1) + '" y="' + (labY + 10.5).toFixed(1) + '" fill="#9aa0a8" font-size="9.5" font-weight="600" text-anchor="middle" font-family="system-ui, -apple-system, sans-serif">' + esc(lab) + "</text>";
    svg += "</svg>";
    box.innerHTML = svg;
    if (startLabel) startLabel.textContent = shortTime(pts[0].t);
    if (endLabel) endLabel.textContent = chartEndLabel(pts[pts.length - 1].ts, pts[pts.length - 1].t);
    if (midLabel) midLabel.textContent = shortTime(pts[Math.floor((pts.length - 1) / 2)].t);
  }
  function bigMoney(el, value) {
    if (!el) return;
    var n = Number(value);
    if (!isFinite(n)) { el.innerHTML = '<span class="big-int">\u2014</span>'; return; }
    var text = usd(n);
    var dot = text.lastIndexOf(".");
    el.innerHTML = '<span class="big-int">' + esc(dot > 0 ? text.slice(0, dot) : text) + '</span><span class="big-frac">' + esc(dot > 0 ? text.slice(dot) : "") + "</span>";
  }
  function setPill(el, amount, pctVal) {
    if (!el) return;
    var a = Number(amount);
    var arrow = a > 0 ? "\u2191 " : a < 0 ? "\u2193 " : "";
    el.className = "change-pill " + tone(a);
    el.textContent = arrow + signedUsd(amount) + " (" + pct(pctVal) + ")";
  }
  function mktGlyph(market) { return market === "stock" ? "\u25b2" : market === "forex" ? "$" : "\u25c6"; }
  function sizePillText(b) {
    var mode = b.risk_mode || (b.settings && b.settings.risk_mode) || "pct";
    var v = b.risk_value != null ? b.risk_value : (b.settings && b.settings.risk_value);
    if (v == null) return "Risk \u2014";
    if (mode === "usd") return "Risk " + usd(v, 0);
    return "Risk " + (Math.round(Number(v) * 10000) / 100) + "%";
  }

  function statusBlock(prefix, d, bot) {
    var lc = bot ? bot.last_check : latestCheck(d);
    var line = $(prefix + "status-line"), sub = $(prefix + "status-sub"), dot = $(prefix + "dot");
    var stateEl = $(prefix === "bot-" ? "bot-status-state" : "status-state");
    var gapEl = $(prefix === "bot-" ? "bot-status-gap" : "status-gap");
    var pausedEl = $(prefix === "bot-" ? "bot-paused" : "paused"), stale = $(prefix === "bot-" ? "bot-stale" : "stale");
    var paused = bot ? bot.paused : d.global_paused;
    var why = bot ? (bot.paused_reason || (bot.enabled ? "Paused by owner (this bot only)" : "This bot is switched off")) : "Global kill switch is ON";
    var stateText = bot ? botStateText(bot) : homeStateText(d);
    if (stateEl) { stateEl.textContent = "Bot state: " + stateText; }
    if (gapEl) {
      var g = bot ? bot.last_gap : d.last_gap;
      if (g && g.end) { gapEl.textContent = gapText(g); gapEl.className = "status-gap"; }
      else { gapEl.textContent = ""; gapEl.className = "status-gap hidden"; }
    }
    if (paused) {
      pausedEl.className = "banner";
      pausedEl.innerHTML = "Paused (kill switch ON)<span class=\"banner-sub\">" + esc(why) + ". No trades and no market checks. Last check " + ago(lc && lc.ts) + ".</span>";
    } else {
      pausedEl.className = "banner hidden";
    }
    var age = lc && lc.ts ? Date.now() / 1000 - lc.ts : null;
    if (paused) {
      line.textContent = "Paused"; sub.textContent = "Read-only status";
      dot.className = "dot warn"; stale.className = "banner hidden";
    } else if (age == null) {
      line.textContent = "No check yet"; sub.textContent = "Read-only status";
      dot.className = "dot warn"; stale.className = "banner hidden";
    } else {
      line.textContent = "Last checked " + ago(lc.ts);
      sub.textContent = "Read-only \u00b7 " + (lc.ok ? "run OK" : "data errors");
      if (age > STALE_MINUTES * 60) {
        line.textContent = "No check since " + hhmm(lc.ts) + ", the automatic ticker is not running";
        dot.className = "dot warn"; stale.className = "banner warn";
        stale.innerHTML = "No check since " + esc(hhmm(lc.ts)) + ". The automatic ticker is not running, so the schedule may be delayed." +
          "<span class=\"banner-sub\">The bots are alive but idle: " + esc(stateText) + ". " +
          "They are ON and not paused, and will check the market when the next tick runs. " +
          "Tap Refresh now to reload; a manual run in the Actions tab ticks now.</span>";
      } else if (!lc.ok) {
        dot.className = "dot warn"; stale.className = "banner warn";
        stale.innerHTML = "Market data had a problem on the last run.<span class=\"banner-sub\">" + esc((lc.errors || []).slice(0, 2).join(" ")) + " The bot will retry on the next run.</span>";
      } else {
        dot.className = "dot ok"; stale.className = "banner hidden";
      }
    }
  }

  function latestCheck(d) {
    var best = null;
    (d.bots || []).forEach(function (b) {
      var lc = b.last_check;
      if (lc && lc.ts && (!best || lc.ts > best.ts)) best = lc;
    });
    if (best) best.ts = Math.max(best.ts, d.heartbeat_ts || 0);
    return best;
  }

  function renderChallengeCard(d) {
    var box = $("challenge-card");
    if (!box) return;
    var b = null;
    (d.bots || []).forEach(function (x) { if (!b && x && x.challenge) b = x; });
    if (!b) { box.className = "challenge-card hidden"; box.innerHTML = ""; return; }
    var c = b.challenge;
    var toneCls = tone(c.pnl);
    var downLine = c.pnl < 0 ? "Down " + usd(Math.abs(c.pnl)) + " from start" : (c.pnl > 0 ? "Up " + usd(c.pnl) + " from start" : "At " + usd(c.start_balance) + " start");
    var s = tradeSource(b);
    var trades = c.trades != null ? Number(c.trades) : Number(s.closed_trades || 0);
    var winRate = c.win_rate_pct;
    if ((winRate == null || !isFinite(Number(winRate))) && trades > 0 && c.wins != null) winRate = Number(c.wins) / trades * 100;
    var winTxt = trades > 0 && winRate != null && isFinite(Number(winRate)) ? Math.round(Number(winRate)) + "%" : "\u2014";
    var winSub = trades > 0 ? (Number(c.wins || 0) + " of " + trades + " wins") : "No closed trades yet";
    var floorVal = c.floor != null ? Number(c.floor) : 40;
    var floorTxt = usd(floorVal, 0);
    var distVal = c.distance_to_floor_usd != null ? Number(c.distance_to_floor_usd) : Number(c.equity) - floorVal;
    var distTxt = c.dead ? "DEAD" : (distVal <= 0 ? "AT FLOOR" : usd(distVal));
    var distSub = c.dead ? "Run stopped at the floor" : (c.distance_to_floor_pct != null ? Number(c.distance_to_floor_pct).toFixed(1) + "% of equity above floor" : "Equity minus " + floorTxt);
    var ruleTxt = c.rule_line || "1h breakout in the Europe session with break-even after +1R";
    var oldRun = c.old_run || {};
    var shortOpen = (b.open_positions || []).some(function (p) { return p.side === "short"; });
    var oldLink = oldRun.href ? '<a class="challenge-old" href="' + esc(oldRun.href) + '">' +
      '<span class="old-badge">ARCHIVED</span> ' + esc(oldRun.label || "Old run") + ' <span aria-hidden="true">\u203a</span></a>' : "";
    box.className = "challenge-card" + (c.down ? " down" : "");
    box.innerHTML = '<a class="challenge-link" href="#/more/' + encodeURIComponent(b.id) + '">' +
      '<div class="challenge-head"><span class="challenge-name">' + esc(b.name) + '</span>' +
      (shortOpen ? '<span class="tag sell">SHORT OPEN</span>' : '') +
      (c.dead ? '<span class="tag sell">DEAD</span>' : '') +
      '<span class="challenge-tag">PAPER</span><span class="challenge-arrow" aria-hidden="true">\u203a</span></div>' +
      '<div class="challenge-rule">' + esc(ruleTxt) + '</div>' +
      '<div class="challenge-grid">' +
      '<div class="challenge-item"><span class="label">Equity</span><b class="challenge-val ' + toneCls + '">' + usd(c.equity) + '</b><span class="challenge-sub' + (c.pnl < 0 ? ' down' : '') + '">' + esc(downLine) + '</span></div>' +
      '<div class="challenge-item"><span class="label">Days left</span><b class="challenge-val">' + c.days_left + ' of ' + c.days_total + '</b><span class="challenge-sub">ends ' + esc(c.end_date) + '</span></div>' +
      '<div class="challenge-item"><span class="label">Trades</span><b class="challenge-val">' + trades + '</b><span class="challenge-sub">Closed trades this run</span></div>' +
      '<div class="challenge-item"><span class="label">Win rate</span><b class="challenge-val">' + esc(winTxt) + '</b><span class="challenge-sub">' + esc(winSub) + '</span></div>' +
      '<div class="challenge-item"><span class="label">Distance to ' + esc(floorTxt) + ' floor</span><b class="challenge-val">' + esc(distTxt) + '</b><span class="challenge-sub">' + esc(distSub) + '</span></div>' +
      '<div class="challenge-item"><span class="label">Target</span><b class="challenge-val">' + usd(c.target) + '</b></div>' +
      '</div></a>' + oldLink;
  }

  var lastHunt = null;
  function huntNextText(h) {
    if (h && h.next_run) {
      return String(h.next_run).replace("T", " ").replace(/\.\d+/, "")
        .replace(/:\d{2}Z?$/, "").replace(/Z$/, "") + " UTC";
    }
    var now = new Date();
    var addDays = (1 - now.getUTCDay() + 7) % 7;
    if (addDays === 0 && now.getUTCHours() * 60 + now.getUTCMinutes() >= 6 * 60 + 17) addDays = 7;
    var days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
    return days[(now.getUTCDay() + addDays) % 7] + " 06:17 UTC";
  }
  function huntShortLine(h) {
    if (!h || !h.last_run) return "No hunt run yet.";
    var setLeft = Number(h.settings_untested);
    if (!isFinite(setLeft)) setLeft = 0;
    return "Next run " + huntNextText(h) + " \u00b7 " + setLeft + " settings untested";
  }
  function renderHunt(h) {
    lastHunt = h || null;
    var box = $("hunt-body");
    var pill = $("hunt-pill");
    if (!box) return;
    if (!h || !h.last_run) {
      if (pill) pill.textContent = "NO RUN";
      box.innerHTML = '<div class="hunt-empty">No hunt run yet.</div>';
      var moreLine0 = $("more-hunt-line");
      if (moreLine0 && typeof huntShortLine === "function") moreLine0.textContent = huntShortLine(null);
      return;
    }
    var passes = Array.isArray(h.passes) ? h.passes : [];
    var famUntested = Number(h.families_untested);
    if (!isFinite(famUntested)) famUntested = 0;
    var famTotal = Number(h.families_total);
    var setLeft = Number(h.settings_untested);
    if (!isFinite(setLeft)) setLeft = 0;
    var nextChunk = "";
    if (h.next_run) {
      nextChunk = String(h.next_run).replace("T", " ").replace(/\.\d+/, "")
        .replace(/:\d{2}Z?$/, "").replace(/Z$/, "") + " UTC";
    } else {
      var now = new Date();
      var addDays = (1 - now.getUTCDay() + 7) % 7;
      if (addDays === 0 && now.getUTCHours() * 60 + now.getUTCMinutes() >= 6 * 60 + 17) addDays = 7;
      var days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
      nextChunk = days[(now.getUTCDay() + addDays) % 7] + " 06:17 UTC";
    }
    var last = String(h.last_run || h.generated_at || "").replace("T", " ").replace("Z", "").replace(/\.\d+$/, "");
    if (pill) pill.textContent = passes.length ? (passes.length + " PASS") : "NO PASS";
    function num(v, digits) {
      if (v == null || v === "") return "\u2014";
      var n = Number(v);
      return isFinite(n) ? n.toFixed(digits == null ? 2 : digits) : String(v);
    }
    function settingText(s) {
      if (!s || typeof s !== "object") return "";
      return Object.keys(s).sort().map(function (k) { return k + "=" + s[k]; }).join(", ");
    }
    var rows = passes.slice(0, 4).map(function (p) {
      var m = p.metrics || p;
      return '<div class="hunt-pass">' +
        '<div class="hunt-pass-top"><b>' + esc(p.family_label || p.family || "family") + '</b>' +
        '<span class="hunt-pass-set">' + esc(settingText(p.settings)) + '</span></div>' +
        '<div class="hunt-pass-num">n=' + esc(m.trades != null ? m.trades : m.pooled_trades) +
        ' \u00b7 PF ' + esc(num(m.profit_factor, 3)) +
        ' \u00b7 net ' + esc(num(m.net_return_pct, 2)) + '%' +
        ' \u00b7 avg $' + esc(num(m.avg_trade_usd, 2)) +
        ' \u00b7 DD ' + esc(num(m.worst_drawdown_pct, 2)) + '%</div></div>';
    }).join("");
    if (!rows) rows = '<div class="hunt-empty">No family has cleared Gate V2 yet.</div>';
    if (passes.length > 4) rows += '<div class="hunt-more">+' + (passes.length - 4) + ' more passes in the ledger</div>';
    box.innerHTML = '<div class="hunt-next">Next chunk: ' + esc(nextChunk) + ' \u00b7 ' + esc(setLeft) + ' settings untested</div>' +
      '<div class="hunt-grid">' +
      '<div class="hunt-item"><span class="label">Last run</span><b class="hunt-val">' + esc(last) + ' UTC</b>' +
      '<span class="hunt-note">' + esc(h.last_run_date || "") + '</span></div>' +
      '<div class="hunt-item"><span class="label">Families untested</span><b class="hunt-val">' +
      esc(famUntested) + (isFinite(famTotal) ? ' / ' + esc(famTotal) : '') + '</b>' +
      '<span class="hunt-note">' + esc(setLeft) + ' settings left</span></div>' +
      '</div>' +
      '<div class="hunt-passes"><div class="hunt-passes-head">PASSES <span>' + esc(passes.length) + '</span></div>' +
      rows +
      (Array.isArray(h.families_needing_replacement) && h.families_needing_replacement.length ?
        '<div class="hunt-more">Needs replacement: ' + esc(h.families_needing_replacement.map(function (x) { return x.family; }).join(', ')) + '</div>' : '') + '</div>';
    var moreLine = $("more-hunt-line");
    if (moreLine && typeof huntShortLine === "function") moreLine.textContent = huntShortLine(h);
  }

  function loadHunt() {
    return fetch(HUNT_URL + "?t=" + Date.now(), { cache: "no-store" })
      .then(function (res) { if (!res.ok) throw new Error("HTTP " + res.status); return res.json(); })
      .then(renderHunt)
      .catch(function () { renderHunt(null); });
  }

  var lastPoolSummary = "";
  function renderPool(d) {
    var box = $("pool-card");
    if (!box) return;
    var p = d && d.pool;
    if (!p) { box.classList.add("hidden"); return; }
    box.classList.remove("hidden");
    $("pool-total").textContent = usd(p.total, 0);
    $("pool-allocated").textContent = usd(p.allocated);
    $("pool-free").textContent = usd(p.free_cash);
    var inv = $("pool-invariant");
    if (inv) {
      inv.textContent = p.invariant_ok
        ? "Adds up: allocated " + usd(p.allocated) + " + free cash " + usd(p.free_cash) + " = " + usd(p.total, 0) + "."
        : "Allocated and free cash do not add up to " + usd(p.total, 0) + ".";
      inv.className = "small pool-invariant " + (p.invariant_ok ? "ok" : "bad");
    }
    var slicesBox = $("pool-slices");
    if (!slicesBox) return;
    var focused = document.activeElement && slicesBox.contains(document.activeElement);
    var key = JSON.stringify((p.slices || []).map(function (x) {
      return [x.bot_id, x.slice, x.equity, x.pnl, x.slice_lost];
    })) + "|" + p.total + "|" + p.allocated + "|" + p.free_cash;
    if (!focused && key !== lastPoolSummary) {
      lastPoolSummary = key;
      slicesBox.innerHTML = (p.slices || []).map(function (x) {
        var val = x.slice == null ? 0 : Number(x.slice);
        var eq = x.equity == null ? "" : "equity " + usd(x.equity) + " · P/L " + signedUsd(x.pnl || 0);
        return '<label class="pool-slice">' +
          '<span class="pool-slice-name">' + esc(x.name || x.bot_id) + ' <small class="muted">' + esc(x.bot_id) + '</small>' +
          (x.slice_lost ? ' <span class="tag stop">IDLE · slice lost</span>' : '') + '</span>' +
          '<span class="pool-slice-input"><span>$</span><input type="number" inputmode="decimal" min="0" step="50" data-pool-bot="' + esc(x.bot_id) + '" value="' + val + '" aria-label="Slice for ' + esc(x.name || x.bot_id) + '"></span>' +
          '<span class="small muted pool-slice-eq">' + esc(eq) + '</span></label>';
      }).join("");
    }
    var sel = $("dash-tool-bot");
    if (sel) {
      var ids = (d.bots || []).map(function (b) { return b.id; });
      var built = sel.getAttribute("data-built") || "";
      if (built !== ids.join(",")) {
        sel.setAttribute("data-built", ids.join(","));
        sel.innerHTML = (d.bots || []).map(function (b) {
          return '<option value="' + esc(b.id) + '">' + esc(b.name) + '</option>';
        }).join("");
      }
    }
  }

  function savePoolSlices() {
    var p = lastData && lastData.pool;
    if (!p) { setText("pool-result", "Pool data is not loaded yet.", true); return; }
    var inputs = document.querySelectorAll("[data-pool-bot]");
    var allocations = {}, sum = 0, bad = false;
    for (var i = 0; i < inputs.length; i++) {
      var id = inputs[i].getAttribute("data-pool-bot");
      var val = Number(inputs[i].value);
      if (!isFinite(val) || val < 0) { bad = true; break; }
      val = Math.round(val * 100) / 100;
      allocations[id] = val;
      sum += val;
    }
    if (bad) { setText("pool-result", "Each slice must be zero or more dollars.", true); return; }
    sum = Math.round(sum * 100) / 100;
    if (sum > Number(p.total) + 1e-6) {
      setText("pool-result", "Slices sum to " + usd(sum) + ", which exceeds the " + usd(p.total, 0) + " pool. Lower a slice first (free cash would be negative).", true);
      return;
    }
    setText("pool-result", "Saving slices...", false);
    ghGetFile("data/pool.json").then(function (file) {
      if (!file) throw new Error("data/pool.json was not found on GitHub.");
      var doc;
      try { doc = JSON.parse(file.text); } catch (e) { throw new Error("data/pool.json is not valid JSON: " + e.message); }
      doc.version = doc.version || 1;
      doc.total = Number(p.total);
      doc.allocations = allocations;
      doc.updated_at = new Date().toISOString();
      return ghPutFileWithSha("data/pool.json", JSON.stringify(doc, null, 2) + "\n", "Update pool slices from dashboard", file.sha);
    }).then(function () {
      p.allocations = allocations;
      p.allocated = sum;
      p.free_cash = Math.round((Number(p.total) - sum) * 100) / 100;
      p.invariant_ok = Math.abs((p.allocated + p.free_cash) - Number(p.total)) < 1e-6;
      (p.slices || []).forEach(function (x) { if (allocations[x.bot_id] != null) x.slice = allocations[x.bot_id]; });
      // Rebuild slice key so the inputs and summary redraw with saved values.
      lastPoolSummary = "";
      var active = document.activeElement;
      if (active && active.blur) active.blur();
      renderPool(lastData);
      setText("pool-result", "Saved. Free cash is now " + usd(p.free_cash) + ". The next bot check uses the new slices; existing P/L is carried.", false);
    }).catch(function (e) {
      setText("pool-result", "Could not save slices: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }

  function renderExposure(d) {
    var p = d && d.portfolio;
    var sum = $("exposure-summary"), lim = $("exposure-limits");
    var pos = $("exposure-positions"), blk = $("exposure-blocked");
    if (!sum || !lim || !pos || !blk) return;
    if (!p) {
      sum.innerHTML = "";
      lim.innerHTML = '<div class="empty small muted">No exposure data yet. The next bot check fills it.</div>';
      pos.innerHTML = "";
      blk.innerHTML = "";
      return;
    }
    var L = p.limits || {}, U = p.usage || {};
    var risk = U.risk || {}, gross = U.gross || {}, corr = U.crypto || {};
    sum.innerHTML =
      '<div><span class="label">Pool equity</span><b>' + usd(p.pool_equity) + '</b></div>' +
      '<div><span class="label">Open risk</span><b>' + usd(p.open_risk_usd) + '</b></div>' +
      '<div><span class="label">Gross notional</span><b>' + usd(p.gross_notional_usd) + '</b></div>' +
      '<div><span class="label">Correlated crypto</span><b>' + (Number(p.crypto_group_count || 0)) + '</b></div>';
    var riskUsed = risk.used_usd != null ? risk.used_usd : p.open_risk_usd;
    var riskAllowed = risk.allowed_usd != null ? risk.allowed_usd : L.max_pool_risk_usd;
    var riskPct = risk.used_pct != null ? risk.used_pct : p.open_risk_pct;
    var grossUsed = gross.used_usd != null ? gross.used_usd : p.gross_notional_usd;
    var grossAllowed = gross.allowed_usd != null ? gross.allowed_usd : L.max_gross_usd;
    var grossPct = gross.used_pct != null ? gross.used_pct : p.gross_notional_pct;
    var corrUsed = corr.used != null ? corr.used : p.crypto_group_count;
    var corrAllowed = corr.allowed != null ? corr.allowed : L.max_crypto_positions;
    var limitRows = [
      {label: "Pool risk", text: usd(riskUsed) + " (" + Number(riskPct || 0).toFixed(2) + "%) used of " + usd(riskAllowed) + " allowed (" + Number(L.max_pool_risk_pct || 0) + "% max pool risk)"},
      {label: "Correlated crypto", text: Number(corrUsed || 0) + " used of " + Number(corrAllowed || 0) + " allowed (max open crypto positions)"},
      {label: "Gross notional", text: usd(grossUsed) + " (" + Number(grossPct || 0).toFixed(2) + "%) used of " + usd(grossAllowed) + " allowed (" + Number(L.max_gross_pct || 0) + "% max gross)"}
    ];
    lim.innerHTML = limitRows.map(function (r) {
      return '<div class="more-row"><span class="more-main"><b>' + esc(r.label) + '</b>' +
        '<span class="more-sub">' + esc(r.text) + '</span></span></div>';
    }).join("");
    var positions = Array.isArray(p.positions) ? p.positions : [];
    pos.innerHTML = positions.length ? positions.map(function (x) {
      var side = String(x.side || "long").toUpperCase();
      var sub = (x.bot_name || x.bot_id || "Bot") + " \u00b7 " + usd(x.notional || 0) + " notional \u00b7 " +
        usd(x.risk_usd || 0) + " risk to stop" + (x.in_crypto_group ? " \u00b7 crypto group" : "");
      return '<div class="more-row"><span class="more-main"><b>' + esc(String(x.pair || "")) + ' \u00b7 ' + esc(side) + '</b>' +
        '<span class="more-sub">' + esc(sub) + '</span></span></div>';
    }).join("") : '<div class="empty small muted">No open positions.</div>';
    var blocked = Array.isArray(p.blocked_entries) ? p.blocked_entries.slice().reverse().slice(0, 12) : [];
    blk.innerHTML = blocked.length ? blocked.map(function (x) {
      var when = x.time ? String(x.time).replace("T", " ").replace("Z", "") + " UTC" : "";
      return '<div class="more-row"><span class="more-main"><b>' + esc(String(x.pair || "")) + ' \u00b7 ' + esc(String(x.side || "long").toUpperCase()) + '</b>' +
        '<span class="more-sub">' + esc((x.bot_name || x.bot_id || "Bot") + (when ? " \u00b7 " + when : "")) + '</span>' +
        '<span class="more-sub">' + esc(x.reason || "") + '</span></span></div>';
    }).join("") : '<div class="empty small muted">No blocked entries.</div>';
  }

  function renderPortfolioRisk(d) {
    var box = $("portfolio-risk-card");
    if (!box) return;
    var p = (d && d.portfolio) || {};
    var L = p.limits || {};
    if ($("portfolio-max-risk")) $("portfolio-max-risk").value = L.max_pool_risk_pct != null ? L.max_pool_risk_pct : 3;
    if ($("portfolio-max-crypto")) $("portfolio-max-crypto").value = L.max_crypto_positions != null ? L.max_crypto_positions : 3;
    if ($("portfolio-max-gross")) $("portfolio-max-gross").value = L.max_gross_pct != null ? L.max_gross_pct : 40;
    if ($("portfolio-kill-drop")) $("portfolio-kill-drop").value = L.kill_switch_drawdown_pct != null ? L.kill_switch_drawdown_pct : 12;
    var ks = p.kill_switch || {};
    var status = $("portfolio-risk-status");
    if (status) {
      var dd = Number(p.drawdown_pct || 0).toFixed(2);
      var blocked = Array.isArray(p.blocked_entries) ? p.blocked_entries.length : 0;
      status.innerHTML = '<b>Kill switch: ' + (ks.active ? 'ON' : 'OFF') + '</b>' +
        (ks.active ? ' \u2014 ' + esc(ks.reason || 'Pool equity fell from its high.') + ' Paused ' + esc(ks.triggered_at || '') :
          ' \u2014 pool equity ' + usd(p.pool_equity) + ', high ' + usd(p.high_water_equity) + ', down ' + dd + '%') +
        (blocked ? ' \u00b7 ' + blocked + ' blocked entr' + (blocked === 1 ? 'y' : 'ies') : '');
    }
  }

  function savePortfolioLimits() {
    var risk = Number($("portfolio-max-risk").value);
    var count = Number($("portfolio-max-crypto").value);
    var gross = Number($("portfolio-max-gross").value);
    var drop = Number($("portfolio-kill-drop").value);
    if (!isFinite(risk) || risk < 0 || risk > 100) { setText("portfolio-result", "max pool risk must be between 0 and 100.", true); return; }
    if (!isFinite(count) || count < 0 || Math.round(count) !== count) { setText("portfolio-result", "max open crypto positions must be a whole number of 0 or more.", true); return; }
    if (!isFinite(gross) || gross < 0 || gross > 1000) { setText("portfolio-result", "max gross must be between 0 and 1000.", true); return; }
    if (!isFinite(drop) || drop <= 0 || drop > 100) { setText("portfolio-result", "pool kill switch drop must be over 0 and at most 100.", true); return; }
    setText("portfolio-result", "Saving pool limits...", false);
    ghGetFile("data/portfolio.json").then(function (file) {
      if (!file) throw new Error("data/portfolio.json was not found on GitHub.");
      var doc;
      try { doc = JSON.parse(file.text); } catch (e) { throw new Error("data/portfolio.json is not valid JSON: " + e.message); }
      doc.limits = doc.limits || {};
      doc.limits.max_pool_risk_pct = risk;
      doc.limits.max_crypto_positions = Math.round(count);
      doc.limits.max_gross_pct = gross;
      doc.limits.kill_switch_drawdown_pct = drop;
      doc.updated_at = new Date().toISOString();
      return ghPutFileWithSha("data/portfolio.json", JSON.stringify(doc, null, 2) + "\n", "Update pool risk limits from dashboard", file.sha).then(function () { return doc.limits; });
    }).then(function (limits) {
      if (lastData) {
        lastData.portfolio = lastData.portfolio || {};
        lastData.portfolio.limits = limits;
        renderPortfolioRisk(lastData);
        renderExposure(lastData);
      }
      setText("portfolio-result", "Saved. New limits apply on the next bot check.", false);
    }).catch(function (e) {
      setText("portfolio-result", "Could not save pool limits: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }

  function resetPoolKillSwitch() {
    var poolEq = lastData && lastData.portfolio ? lastData.portfolio.pool_equity : null;
    setText("portfolio-result", "Resetting pool kill switch...", false);
    ghGetFile("data/portfolio.json").then(function (file) {
      if (!file) throw new Error("data/portfolio.json was not found on GitHub.");
      var doc;
      try { doc = JSON.parse(file.text); } catch (e) { throw new Error("data/portfolio.json is not valid JSON: " + e.message); }
      doc.kill_switch = doc.kill_switch || {};
      doc.kill_switch.active = false;
      doc.kill_switch.alert_sent = false;
      doc.kill_switch.reset_at = new Date().toISOString();
      doc.kill_switch.reset_by = "owner";
      if (poolEq != null && isFinite(Number(poolEq))) doc.high_water_equity = Number(poolEq);
      doc.updated_at = new Date().toISOString();
      return ghPutFileWithSha("data/portfolio.json", JSON.stringify(doc, null, 2) + "\n", "Reset pool kill switch from dashboard", file.sha).then(function () { return doc; });
    }).then(function (doc) {
      return ghGetFile("data/PAUSED").then(function (pf) {
        if (pf && pf.sha) return ghDeleteFile("data/PAUSED", pf.sha, "Reset pool kill switch from dashboard");
        return null;
      }).catch(function () { return null; }).then(function () { return doc; });
    }).then(function (doc) {
      if (lastData && lastData.portfolio) {
        lastData.portfolio.kill_switch = doc.kill_switch;
        lastData.portfolio.high_water_equity = doc.high_water_equity != null ? doc.high_water_equity : lastData.portfolio.high_water_equity;
        renderPortfolioRisk(lastData);
        renderExposure(lastData);
      }
      try { ghDispatchWorkflow("bot.yml", { mode: "reset_pool" }).catch(function () { /* dashboard file reset already done */ }); } catch (e) { /* dashboard file reset already done */ }
      setText("portfolio-result", "Pool kill switch reset. Bots resume on the next check.", false);
    }).catch(function (e) {
      setText("portfolio-result", "Could not reset pool kill switch: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }

  function renderPoolSlice(b) {
    var box = $("bot-pool-body");
    if (!box) return;
    if (!b.pool_member) {
      box.innerHTML = '<p class="small muted">Separate challenge wallet: not part of the $50,000 pool. It keeps its own $100 start and end date. Equity ' + usd(b.equity) + '.</p>';
      return;
    }
    var carried = Number(b.carried_pnl || 0);
    box.innerHTML =
      '<div class="kv"><span>Slice assigned from pool</span><b>' + usd(b.pool_slice) + '</b></div>' +
      '<div class="kv"><span>This bot’s own P/L carried (realised + unrealised)</span><b class="' + tone(carried) + '">' + signedUsd(carried) + '</b></div>' +
      '<div class="kv"><span>Bot equity = slice + own P/L</span><b>' + usd(b.slice_equity != null ? b.slice_equity : b.equity) + '</b></div>' +
      '<div class="kv"><span>Slice cash available for new margin</span><b>' + usd(b.slice_cash) + '</b></div>' +
      '<div class="kv"><span>Pool free cash (all bots)</span><b>' + usd(b.pool_free_cash) + '</b></div>' +
      (b.slice_lost
        ? '<p class="reason">This bot’s slice is used up or lost. It sits idle and opens no new positions until the owner adds more slice on the home dashboard under Fixed equity pool.</p>'
        : '<p class="small muted">Change this slice on the home dashboard under Fixed equity pool. It can only open positions its slice and free cash support.</p>');
  }

  function renderBrackets(b) {
    var box = $("bot-brackets");
    if (!box) return;
    var infos = b.brackets || [];
    if (!infos.length) {
      box.innerHTML = '<div class="empty">No Binance USD-M bracket table for this pair (forex or stock, or no bracket data).</div>';
      return;
    }
    box.innerHTML = infos.map(function (info) {
      var rows = (info.table || []).map(function (r) {
        var cur = info.bracket && info.bracket.seq === r.seq;
        return '<tr class="' + (cur ? "current" : "") + '"><td>' + esc(r.seq) + '</td><td>' + usd(r.floor, 0) + ' – ' + usd(r.cap, 0) + '</td><td>' + Number(r.max_leverage).toFixed(0) + 'x</td><td>' + Number(r.maintenance_margin_pct).toFixed(2) + '%</td></tr>';
      }).join("");
      return '<div class="bracket-block">' +
        '<div class="bracket-head"><b>' + esc(info.pair) + '</b> <span class="muted small">(' + esc(info.symbol || "") + ')</span> ' +
        '<span class="mini-pill">Effective cap ' + Number(info.effective_leverage_cap || 1) + 'x</span> ' +
        '<span class="muted small">Bot setting ' + Number(info.leverage_set || 1) + 'x · bracket max ' + (info.bracket_max_leverage == null ? "—" : Number(info.bracket_max_leverage).toFixed(0) + "x") + ' · MMR ' + Number((info.maintenance_margin_rate || 0) * 100).toFixed(2) + '%</span></div>' +
        '<div class="table-wrap"><table class="bracket-table"><thead><tr><th>#</th><th>Notional bracket</th><th>Max leverage</th><th>Maint. margin</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
        '<p class="small muted">Reference notional ' + usd(info.reference_notional || 0) + '. Highlighted row is the bracket this size sits in. Leverage ceiling = lower of the bot setting and this bracket max; a tighter bracket cuts leverage, never the cap.</p>' +
        '</div>';
    }).join("");
  }

  function calcCheckHtml(c, b) {
    if (!c) return '<div class="empty">No calculator check yet. This bot needs one market check with a price and stop; tap Run calculator check to run it on the server.</div>';
    var isShort = c.side === "short";
    var head = '<div class="pos-head"><span class="pos-pair">' + esc(c.pair || "") + ' <span class="tag ' + (isShort ? "sell" : "info") + '">' + (isShort ? "SHORT" : "LONG") + ' · ' + (c.kind === "position" ? "OPEN POSITION" : "CALCULATOR CHECK") + '</span></span></div>';
    if (c.skip) {
      return '<article class="pos">' + head + '<p class="reason">Trade skipped: ' + esc(c.reason || "no trade") + '</p></article>';
    }
    return '<article class="pos">' + head +
      '<div class="kv"><span>Entry / stop</span><b>' + price(c.entry, b.market) + ' / ' + price(c.stop, b.market) + '</b></div>' +
      '<div class="kv"><span>Size (notional)</span><b>' + qty(c.qty) + ' (' + usd(c.notional) + ')</b></div>' +
      '<div class="kv"><span>Margin used</span><b>' + usd(c.margin) + '</b></div>' +
      '<div class="kv"><span>Expected loss at stop</span><b>' + usd(c.risk_amount != null ? c.risk_amount : c.risk_planned) + ' (' + Number(c.risk_pct || 0).toFixed(2) + '% of equity)</b></div>' +
      '<div class="kv"><span>Leverage used / effective cap</span><b>' + Number(c.leverage_used || 1) + 'x / ' + Number(c.effective_leverage_cap || 1) + 'x (set ' + Number(c.leverage_set || 1) + 'x)</b></div>' +
      (c.bracket ? '<div class="kv"><span>Bracket / maintenance margin</span><b>#' + esc(c.bracket.seq) + ' · ' + Number(c.maintenance_margin_rate || 0).toFixed(2) + '% MMR</b></div>' : '') +
      (c.liquidation_price ? '<div class="kv stop"><span>Liquidation price (paper est.)</span><b>' + price(c.liquidation_price, b.market) + '</b></div>' : '') +
      '<div class="kv"><span>Fees round trip / funding per day</span><b>' + usd(c.round_trip_fee) + ' / ' + usd(c.funding_est_per_day) + '</b></div>' +
      (c.exit_plan_lines && c.exit_plan_lines.length
        ? '<div class="kv exit-plan"><span>Exit plan</span><b>' + c.exit_plan_lines.map(function (line) { return esc(line); }).join('<br>') + '</b></div>'
        : '') +
      (c.bracket_capped ? '<p class="calc-cap-note">Bracket cap applied: leverage was cut to fit this notional bracket.</p>' : '') +
      '</article>';
  }
  function renderCalcCheck(b) {
    var box = $("bot-calc-check");
    if (!box) return;
    box.innerHTML = calcCheckHtml(b.calculator_check || b.calculator, b);
  }

  function backtestWhen(raw) {
    if (!raw) return "—";
    return String(raw).replace("T", " ").replace("Z", " UTC");
  }
  function backtestDuration(sec) {
    var s = Number(sec);
    if (sec == null || !isFinite(s) || s < 0) return "—";
    if (s < 1) return s.toFixed(2) + "s";
    if (s < 60) return s.toFixed(1) + "s";
    var m = Math.floor(s / 60), r = Math.round(s - m * 60);
    return m + "m " + r + "s";
  }
  var GATE_CHECK_LABELS = {
    min_pooled_trades: "at least 30 pooled trades",
    min_symbols_with_trades: "at least 2 symbols with trades",
    profit_factor_above_1_2: "profit factor above 1.2",
    net_return_above_0: "net return above 0 after fees",
    avg_trade_above_0: "average trade above 0",
    worst_drawdown_under_25: "worst drawdown under 25%"
  };
  function renderBotBacktest(b) {
    var box = $("bot-backtest");
    if (!box) return;
    var r = b.backtest;
    if (!r || !r.stats) {
      box.innerHTML = '<div class="empty">No saved backtest for this bot yet. Tap Backtest saved settings: it runs on the server on cached candles with this bot\'s exact saved settings and the same cost model (fees, measured slippage, funding on perps, borrow on shorts), then shows a Gate V2 score card. These are backtest numbers on saved settings, kept apart from live paper results.</div>';
      return;
    }
    var st = r.stats || {}, ho = (r.holdout || {}).stats || {};
    var scorer = window.BotScorecard;
    if (r.format !== "bot-backtest-2" || !scorer) {
      box.innerHTML = '<div class="bt-summary">' +
        '<p class="small muted">Saved backtest (older format)' + (r.generated_at ? " · " + esc(backtestWhen(r.generated_at)) : "") + ' · start ' + usd(r.starting_balance != null ? r.starting_balance : b.pool_slice, 0) + '</p>' +
        '<div class="stat-grid">' +
        '<div><span class="label">Return (all)</span><b>' + pct(st.total_return_pct) + '</b></div>' +
        '<div><span class="label">Unseen holdout</span><b>' + pct(ho.total_return_pct) + '</b></div>' +
        '<div><span class="label">Trades</span><b>' + esc(st.trades == null ? "—" : st.trades) + '</b></div>' +
        '<div><span class="label">Win rate</span><b>' + (st.win_rate_pct == null ? "—" : Number(st.win_rate_pct).toFixed(1) + "%") + '</b></div>' +
        '<div><span class="label">Max drawdown</span><b>-' + Number(st.max_drawdown_pct || 0).toFixed(2) + '%</b></div>' +
        '<div><span class="label">Fees / funding</span><b>' + usd(st.fees_paid) + ' / ' + usd(st.funding_paid || 0) + '</b></div>' +
        '</div><p class="small muted">' + esc(r.note || "") + ' Tap Backtest saved settings to get the Gate V2 score card and owner stats.</p></div>';
      return;
    }
    var head = scorer.scoreHeadline(r);
    var verdict = r.gate_v2 || {};
    var checks = verdict.checks || {};
    var staleKeys = scorer.staleKeys(b, r);
    var stale = staleKeys.length > 0;
    var cr = r.candle_range || {};
    var range = (cr.first_bar_utc || cr.last_bar_utc)
      ? backtestWhen(cr.first_bar_utc) + " → " + backtestWhen(cr.last_bar_utc)
      : "—";
    if (cr.bars_in_range != null) range += " (" + esc(cr.bars_in_range) + " bars)";
    var ratio = st.avg_win_loss_ratio;
    var avgWinLoss = usd(st.avg_win) + " vs " + usd(st.avg_loss) + (ratio == null ? "" : " (" + Number(ratio).toFixed(2) + ":1)");
    var checksHtml = Object.keys(GATE_CHECK_LABELS).map(function (k) {
      var ok = checks[k] === true;
      return '<span class="gate-check ' + (ok ? "ok" : "bad") + '">' + (ok ? "✓" : "✗") + ' ' + esc(GATE_CHECK_LABELS[k]) + '</span>';
    }).join(" ");
    var missing = (r.missing_symbols || []);
    var passClass = head.passed === true ? "pass" : (head.passed === false ? "fail" : "");
    box.innerHTML = '<div class="bt-summary" data-backtest-format="bot-backtest-2" data-stale="' + (stale ? "1" : "0") + '">' +
      (stale ? '<p class="banner warn bot-backtest-stale" role="status">Stale backtest: the bot\'s saved settings changed since this run (' + esc(staleKeys.join(", ")) + '). Run backtest again for a fresh score.</p>' : '') +
      '<p class="small muted bot-backtest-scope"><b>Backtest on saved settings, not live paper results.</b> Gate V2 test on this full loaded history up to the last closed candle, not the sealed unseen split used by the original research.</p>' +
      '<p class="bot-backtest-score ' + passClass + '"><span class="tag ' + passClass + '">' + esc(head.label) + '</span> <b>Gate V2: ' + esc(head.label) + '</b> — ' + esc(head.reason) + '</p>' +
      '<p class="small muted gate-checks">' + checksHtml + '</p>' +
      '<div class="stat-grid">' +
      '<div><span class="label">Trades</span><b>' + esc(st.trades == null ? "—" : st.trades) + '</b></div>' +
      '<div><span class="label">Profit factor</span><b>' + (st.profit_factor == null ? "—" : Number(st.profit_factor).toFixed(2)) + '</b></div>' +
      '<div><span class="label">Net after fees</span><b>' + pct(st.total_return_pct) + '</b></div>' +
      '<div><span class="label">Average trade</span><b>' + usd(st.avg_trade_usd) + '</b></div>' +
      '<div><span class="label">Drawdown (worst)</span><b>-' + Number(st.max_drawdown_pct || 0).toFixed(2) + '%</b></div>' +
      '<div><span class="label">Longest losing streak</span><b>' + esc(st.longest_losing_streak == null ? "—" : st.longest_losing_streak + " trades") + '</b></div>' +
      '<div><span class="label">Avg win vs avg loss</span><b>' + avgWinLoss + '</b></div>' +
      '<div><span class="label">Worst losing days</span><b>' + esc(st.worst_losing_days == null ? "—" : st.worst_losing_days + " days") + '</b></div>' +
      '</div>' +
      '<p class="small muted bot-backtest-meta">Last ran ' + esc(backtestWhen(r.finished_at || r.generated_at)) +
        ' · took ' + esc(backtestDuration(r.duration_seconds)) +
        ' · candles ' + range +
        (cr.last_closed_candle_utc ? ' · last closed candle ' + esc(backtestWhen(cr.last_closed_candle_utc)) : '') +
        ' · start ' + usd(r.starting_balance != null ? r.starting_balance : b.pool_slice, 0) + '</p>' +
      '<p class="small muted">' + esc(r.note || "") + '</p>' +
      (missing.length ? '<p class="reason">Not tested because no cached candles exist for: ' + esc(missing.join(", ")) + '.</p>' : '') +
      (stale ? '' : '<p class="small muted">Saved settings match this result.</p>') +
      '</div>';
  }

  // ---------------------------------------------------------------------
  // Saved profiles: independent copies of bot settings. Editing a profile
  // never changes bots already created from it.
  // ---------------------------------------------------------------------
  var PROFILE_KEYS = ["market","symbol","timeframe","strategy","strategy_id","profile","data_source",
    "source_symbol","leverage","leverage_max","risk_mode","risk_value","maker_entry","slippage_mode",
    "allow_shorts","aggressiveness","drawdown_pause_pct","day_entry","day_exit","note","ma_period",
    "breakout","slope_lb","exit_ma","entry_type","stop_mode","stop_value","atr_period",
    "band_candle_minutes","band_candles","stop_atr","exit_mode","max_band_atr","pullback",
    "filter_ma","filter_slope_lb","confirm_candles","volume_gate","volume_lookback",
    "volume_factor","volume_direction","take_profit_r","break_even","trail_atr","trailing_atr"];
  var savedProfilesCache = [];
  function settingsFromBotForProfile(b) {
    var out = {};
    function copyFrom(src) {
      if (!src || typeof src !== "object") return;
      PROFILE_KEYS.forEach(function (k) {
        if (src[k] !== undefined && src[k] !== null) out[k] = src[k];
      });
    }
    if (b && b.settings) copyFrom(b.settings);
    copyFrom(b);
    if (b && b.rule_settings) copyFrom(b.rule_settings);
    return out;
  }
  function savedProfileById(id) {
    for (var i = 0; i < savedProfilesCache.length; i++) if (savedProfilesCache[i].id === id) return savedProfilesCache[i];
    return null;
  }
  function profileRuleSummary(p) {
    if (p.rule) return p.rule;
    var s = p.settings || {}, bits = [];
    if (s.ma_period != null) bits.push(s.ma_period + "-bar avg");
    if (s.exit_ma != null) bits.push("exit " + s.exit_ma + "-bar avg");
    if (s.stop_mode && s.stop_value != null) bits.push(s.stop_mode + " stop " + s.stop_value);
    if (s.take_profit_r) bits.push("TP " + s.take_profit_r + "R");
    if (s.break_even) bits.push("break-even after fees");
    if (s.trail_atr || s.trailing_atr) bits.push("trail " + (s.trail_atr || s.trailing_atr) + " ATR");
    return bits.join(", ");
  }
  function profileMetaLine(p) {
    var s = p.settings || {};
    var risk = s.risk_mode === "usd" ? "$" + Number(s.risk_value || 0) : Number((s.risk_value || 0) * 100).toFixed(2).replace(/\.00$/, "") + "%";
    return marketName(s.market || "crypto") + " \u00b7 " + (s.symbol || (s.market === "crypto" ? "BTC/USD" : "")) + " \u00b7 " +
      tfShort(s.timeframe || "4h") + " \u00b7 " + (s.strategy || "trend") + " \u00b7 risk " + risk +
      " \u00b7 " + Number(s.leverage || 1) + "x";
  }
  function fillProfileEditFields() {
    var id = readRaw("profile-edit-id");
    var p = savedProfileById(id);
    if (!p) return;
    var s = p.settings || {};
    if ($("profile-edit-name")) $("profile-edit-name").value = p.name || "";
    if ($("profile-edit-risk")) $("profile-edit-risk").value = s.risk_mode === "usd" ? s.risk_value : Number((s.risk_value || 0) * 100);
    if ($("profile-edit-leverage")) $("profile-edit-leverage").value = s.leverage || 1;
    if ($("profile-edit-stop")) $("profile-edit-stop").value = s.stop_value == null ? "" : s.stop_value;
  }
  function profileListMeta(p) {
    var s = p.settings || {};
    return marketName(s.market || "crypto") + " \u00b7 " + (s.symbol || (s.market === "crypto" ? "BTC/USD" : "\u2014")) + " \u00b7 " +
      tfShort(s.timeframe || "4h") + " \u00b7 " + (s.strategy_id || s.strategy || "trend");
  }
  function profileSavedDate(p) {
    var raw = p.created_at || p.updated_at || "";
    return String(raw).slice(0, 10) || "\u2014";
  }
  function renderSavedProfiles(d) {
    var list = (d && d.saved_profiles) || [];
    savedProfilesCache = list;
    var count = $("profiles-count");
    if (count) count.textContent = "(" + list.length + ")";
    var box = $("saved-profiles");
    if (box) {
      box.innerHTML = list.length ? list.map(function (p) {
        var name = esc(p.name || p.id);
        return '<div class="profile-row" data-profile-id="' + esc(p.id) + '">' +
          '<button class="profile-row-main" type="button" data-profile-use="' + esc(p.id) + '" ' +
          'aria-label="Create a bot from ' + name + '">' +
          '<span class="profile-row-name">' + name + '</span>' +
          '<span class="profile-row-meta">' + esc(profileListMeta(p)) + '</span>' +
          '<span class="profile-row-date">Saved ' + esc(profileSavedDate(p)) + '</span>' +
          '</button>' +
          '<button class="btn profile-delete-btn" type="button" data-profile-delete="' + esc(p.id) + '" ' +
          'aria-label="Delete saved profile ' + name + '">Delete</button>' +
          '<div class="profile-confirm hidden" data-confirm-for="' + esc(p.id) + '">' +
          '<span class="small">Delete saved profile &ldquo;' + name + '&rdquo;? Bots already made from it keep their settings.</span>' +
          '<button class="btn profile-confirm-delete" type="button" data-profile-delete-confirm="' + esc(p.id) + '">Delete profile</button>' +
          '<button class="btn" type="button" data-profile-delete-cancel="' + esc(p.id) + '">Cancel</button>' +
          '</div>' +
          '</div>';
      }).join("") : '<div class="empty">No saved profiles yet. Pick a bot and save its settings as a named profile.</div>';
    }
    var src = $("profile-source-bot");
    if (src) {
      var prev = src.value;
      src.innerHTML = ((d && d.bots) || []).filter(function (b) { return !b.challenge; }).map(function (b) {
        return '<option value="' + esc(b.id) + '">' + esc(b.name || b.id) + '</option>';
      }).join("");
      if (prev && Array.prototype.some.call(src.options, function (o) { return o.value === prev; })) src.value = prev;
    }
    var editSel = $("profile-edit-id");
    if (editSel) {
      var prevE = editSel.value;
      editSel.innerHTML = list.map(function (p) { return '<option value="' + esc(p.id) + '">' + esc(p.name || p.id) + '</option>'; }).join("");
      if (prevE && list.some(function (p) { return p.id === prevE; })) editSel.value = prevE;
      fillProfileEditFields();
    }
    var newSel = $("new-profile-select");
    if (newSel) {
      var prevN = newSel.value;
      newSel.innerHTML = '<option value="">Start from scratch</option>' + list.map(function (p) {
        return '<option value="' + esc(p.id) + '">' + esc(p.name || p.id) + '</option>';
      }).join("");
      if (prevN && list.some(function (p) { return p.id === prevN; })) newSel.value = prevN;
    }
  }
  function applyProfileToCreate(p) {
    if (!p) return;
    var s = p.settings || {};
    if (s.market && $("new-market")) {
      $("new-market").value = s.market;
      fillCreateOptions(false);
    }
    if (s.symbol && $("new-symbol")) {
      $("new-symbol").value = s.symbol;
      if ($("new-symbol").value !== s.symbol) {
        var o = document.createElement("option"); o.value = s.symbol; o.textContent = s.symbol; $("new-symbol").appendChild(o);
        $("new-symbol").value = s.symbol;
      }
    }
    if (s.timeframe && $("new-timeframe")) {
      $("new-timeframe").value = s.timeframe;
      if ($("new-timeframe").value !== s.timeframe) {
        var ot = document.createElement("option"); ot.value = s.timeframe; ot.textContent = s.timeframe; $("new-timeframe").appendChild(ot);
        $("new-timeframe").value = s.timeframe;
      }
    }
    populateCreateStrategies(false);
    if (s.strategy_id && $("new-strategy")) {
      var has = Array.prototype.some.call($("new-strategy").options, function (o) { return o.value === s.strategy_id; });
      if (has) $("new-strategy").value = s.strategy_id;
    }
    var stDef = strategyById($("new-strategy") ? $("new-strategy").value : "trend-breakout");
    if ($("new-strategy-status")) $("new-strategy-status").textContent = strategyStatusText(stDef);
    if ($("new-strategy-settings")) renderStrategyFields($("new-strategy-settings"), stDef, s, "new-rule-");
    if ($("new-risk-mode")) $("new-risk-mode").value = s.risk_mode || "pct";
    if ($("new-risk-value")) $("new-risk-value").value = s.risk_mode === "usd" ? (s.risk_value || 0) : Number((s.risk_value == null ? 0.01 : s.risk_value) * 100);
    if ($("new-leverage")) $("new-leverage").value = s.leverage || 1;
    if ($("new-fee-mode")) $("new-fee-mode").value = s.maker_entry ? "maker" : "taker";
    if ($("new-slippage-mode")) $("new-slippage-mode").value = s.slippage_mode || "measured";
    if (s.aggressiveness && $("new-aggressiveness")) $("new-aggressiveness").value = s.aggressiveness;
    applyCreateAggressiveness();
    var slice = readNum("new-pool-slice");
    if (!isFinite(slice) || slice <= 0) {
      var free = lastData && lastData.pool ? Number(lastData.pool.free_cash || 0) : 0;
      if (free > 0 && $("new-pool-slice")) $("new-pool-slice").value = Math.min(1000, free);
    }
    if ($("new-name") && !$("new-name").value) $("new-name").value = p.name || "";
  }
  function saveProfileFromForm() {
    var name = readRaw("profile-name");
    var bid = readRaw("profile-source-bot");
    if (!name) { setText("saved-profiles-result", "Give the saved profile a name.", true); return; }
    setText("saved-profiles-result", "Saving profile...", false);
    var rawBot = null;
    readRegistry().then(function (r) {
      (r.doc.bots || []).forEach(function (b) { if (b.id === bid) rawBot = b; });
    }).catch(function () {}).then(function () {
      if (!rawBot && lastData) (lastData.bots || []).forEach(function (b) { if (b.id === bid) rawBot = b; });
      if (!rawBot) throw new Error("Pick a bot to copy first.");
      return ghGetFile("data/saved_profiles.json");
    }).then(function (file) {
      var doc;
      try { doc = file ? JSON.parse(file.text) : { version: 1, profiles: [] }; } catch (e) { throw new Error("data/saved_profiles.json is not valid JSON: " + e.message); }
      doc.version = doc.version || 1;
      doc.profiles = doc.profiles || [];
      var ids = doc.profiles.map(function (p) { return p.id; });
      var base = slugId(name), pid = base, n = 2;
      while (ids.indexOf(pid) >= 0) { pid = base.slice(0, 22) + "-" + n; n++; }
      var nowIso = new Date().toISOString().slice(0, 19) + "Z";
      doc.profiles.push({ id: pid, name: name, source_bot: bid, created_at: nowIso, updated_at: nowIso,
        settings: settingsFromBotForProfile(rawBot) });
      return ghPutFileWithSha("data/saved_profiles.json", JSON.stringify(doc, null, 2) + "\n",
        "profiles: save " + pid + " from " + bid, file ? file.sha : null);
    }).then(function () {
      setText("saved-profiles-result", "Saved profile " + name + ". Editing it later does not change existing bots.", false);
      if ($("profile-name")) $("profile-name").value = "";
      return ghGetFile("data/saved_profiles.json");
    }).then(function (file) {
      if (file && lastData) {
        try { var doc = JSON.parse(file.text); lastData.saved_profiles = (doc.profiles || []).map(function (p) { return Object.assign({}, p, { rule: profileRuleSummary(p) }); }); renderSavedProfiles(lastData); } catch (e) {}
      }
    }).catch(function (e) {
      setText("saved-profiles-result", "Could not save profile: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }
  function updateProfileFromForm() {
    var id = readRaw("profile-edit-id");
    if (!id) { setText("saved-profiles-result", "Pick a saved profile first.", true); return; }
    var name = readRaw("profile-edit-name");
    if (!name) { setText("saved-profiles-result", "Give the saved profile a name.", true); return; }
    var risk = readNum("profile-edit-risk"), lev = readNum("profile-edit-leverage"), stop = readNum("profile-edit-stop");
    setText("saved-profiles-result", "Updating profile...", false);
    ghGetFile("data/saved_profiles.json").then(function (file) {
      if (!file) throw new Error("data/saved_profiles.json was not found on GitHub.");
      var doc; try { doc = JSON.parse(file.text); } catch (e) { throw new Error("data/saved_profiles.json is not valid JSON: " + e.message); }
      var p = (doc.profiles || []).filter(function (x) { return x.id === id; })[0];
      if (!p) throw new Error("Saved profile not found.");
      p.name = name;
      p.settings = p.settings || {};
      if (isFinite(risk) && risk > 0) p.settings.risk_value = p.settings.risk_mode === "usd" ? risk : risk / 100;
      if (isFinite(lev) && lev >= 1) p.settings.leverage = lev;
      if (isFinite(stop) && stop >= 0) p.settings.stop_value = stop;
      p.updated_at = new Date().toISOString().slice(0, 19) + "Z";
      return ghPutFileWithSha("data/saved_profiles.json", JSON.stringify(doc, null, 2) + "\n", "profiles: update " + id, file.sha);
    }).then(function () {
      setText("saved-profiles-result", "Updated saved profile only. Bots already made from it keep their copied settings.", false);
      return ghGetFile("data/saved_profiles.json");
    }).then(function (file) {
      if (file && lastData) {
        try { var doc = JSON.parse(file.text); lastData.saved_profiles = (doc.profiles || []).map(function (p) { return Object.assign({}, p, { rule: profileRuleSummary(p) }); }); renderSavedProfiles(lastData); } catch (e) {}
      }
    }).catch(function (e) {
      setText("saved-profiles-result", "Could not update profile: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }
  function deleteProfileFromForm() {
    deleteProfileById(readRaw("profile-edit-id"));
  }
  function deleteProfileById(id) {
    if (!id) { setText("saved-profiles-result", "Pick a saved profile first.", true); return; }
    ghGetFile("data/saved_profiles.json").then(function (file) {
      if (!file) throw new Error("data/saved_profiles.json was not found on GitHub.");
      var doc; try { doc = JSON.parse(file.text); } catch (e) { throw new Error("data/saved_profiles.json is not valid JSON: " + e.message); }
      doc.profiles = (doc.profiles || []).filter(function (x) { return x.id !== id; });
      return ghPutFileWithSha("data/saved_profiles.json", JSON.stringify(doc, null, 2) + "\n", "profiles: delete " + id, file.sha);
    }).then(function () {
      setText("saved-profiles-result", "Deleted saved profile. Bots already made from it are not touched.", false);
      return ghGetFile("data/saved_profiles.json");
    }).then(function (file) {
      if (file && lastData) {
        try { var doc = JSON.parse(file.text); lastData.saved_profiles = (doc.profiles || []).map(function (p) { return Object.assign({}, p, { rule: profileRuleSummary(p) }); }); renderSavedProfiles(lastData); } catch (e) {}
      }
    }).catch(function (e) {
      setText("saved-profiles-result", "Could not delete profile: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }

  var HOME_BOT_KEY = "paperbot_home_bot";
  var homeBotId = null;
  function readHomeBot() {
    try { return localStorage.getItem(HOME_BOT_KEY) || ""; } catch (e) { return ""; }
  }
  function writeHomeBot(id) {
    try { if (id) localStorage.setItem(HOME_BOT_KEY, id); } catch (e) { /* private mode */ }
  }
  function resolveHomeBot(bots, wanted) {
    var list = bots || [];
    if (!list.length) return null;
    var id = wanted || "";
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].id === id) return list[i];
    }
    for (var j = 0; j < list.length; j++) {
      if (list[j] && list[j].id === "challenge-50-to-1000") return list[j];
    }
    for (var k = 0; k < list.length; k++) {
      if (list[k] && list[k].challenge) return list[k];
    }
    return list[0] || null;
  }
  function botRuleLine(b) {
    if (!b) return "";
    if (b.challenge && b.challenge.rule_line) return b.challenge.rule_line;
    var p = String(b.profile_label || "").toLowerCase();
    var s = String(b.strategy || "").toLowerCase();
    if (s === "pinbar" || p.indexOf("pinbar") >= 0) return "Daily pin bar at a key level, long and short";
    if (s === "volume-breakout") return "Daily volume breakout above the 55-day high";
    if (s === "daytrade") return "15m day trades with the 4h trend filter";
    if (b.profile === "crypto-session-1h") return "1h breakout in the Europe session, break-even after +1R";
    if (p.indexOf("crypto") >= 0) return "Crypto trend breakout on closed candles with an ATR stop";
    if (p.indexOf("stock") >= 0) return "Stock trend breakout on daily candles with an ATR stop";
    if (p.indexOf("forex") >= 0) return "Forex opening range breakout with an ATR stop";
    return "Trend breakout on closed candles with an ATR stop";
  }
  function homeStatusDot(b) {
    if (!b) return "ok";
    if (b.kill_triggered || b.stopped) return "bad";
    if (!b.enabled || b.paused) return "warn";
    return "ok";
  }
  function runStatusText(b) {
    if (!b) return "";
    if (b.kill_triggered) return "DEAD \u00b7 kill floor";
    if (b.stopped) return botStateLabel(b);
    if (!b.enabled) return "OFF";
    if (b.paused) return "PAUSED";
    var c = b.challenge || {};
    if (c.days_left != null) return c.days_left + " days left \u00b7 ends " + c.end_date;
    var tl = Number(b.time_left_seconds);
    if (isFinite(tl) && tl > 0) return Math.ceil(tl / 86400) + " days left" + (b.run_ends_at ? " \u00b7 ends " + shortTime(b.run_ends_at) : "");
    if (b.run_ends_at) return "Ends " + shortTime(b.run_ends_at);
    return "ON \u00b7 no end date";
  }
  function changePillHtml(amount, pctVal) {
    var a = Number(amount);
    var arrow = a > 0 ? "\u2191 " : a < 0 ? "\u2193 " : "";
    return '<span class="change-pill ' + tone(a) + '">' + arrow + signedUsd(amount) + " (" + pct(pctVal) + ")</span>";
  }
  function renderHomeSelected(d) {
    var box = $("home-selected");
    var b = resolveHomeBot(d.bots, homeBotId);
    if (box) {
      if (!b || b.challenge) {
        box.className = "selected-block hidden";
        box.innerHTML = "";
      } else {
        box.className = "selected-block";
        var selectedWin = winRateInfo(tradeSource(b));
        box.innerHTML = '<a class="selected-link" href="#/more/' + encodeURIComponent(b.id) + '">' +
          '<div class="selected-top"><span class="mkt-icon ' + esc(b.market) + '">' + esc(mktGlyph(b.market)) + '</span>' +
          '<span class="selected-name">' + esc(b.name) + '</span><span class="dot ' + homeStatusDot(b) + '"></span></div>' +
          '<div class="selected-rule">' + esc(botRuleLine(b)) + '</div>' +
          '<div class="selected-nums">' +
          '<div><span class="label">Equity</span><b class="' + tone(b.pnl) + '">' + usd(b.equity) + '</b></div>' +
          '<div><span class="label">Since start</span>' + changePillHtml(b.pnl, b.pnl_pct) + '</div>' +
          '<div><span class="label">Run</span><b class="selected-run">' + esc(runStatusText(b)) + '</b></div>' +
          '</div><span class="selected-more">More for this bot \u203a</span></a>';
      }
    }
    if ($("home-chart-title")) $("home-chart-title").textContent = b ? (b.name + " equity") : "Equity";
    chart($("home-chart"), $("home-chart-start"), $("home-chart-end"), b ? b.curve : [], b ? b.starting_balance : 0, "home");
    return b;
  }
  // Legacy card classes botcard-win / botcard-waiting moved to the bot detail views.
  function renderHomeBotList(d, b) {
    var box = $("home-bots");
    if (!box) return;
    box.innerHTML = (d.bots || []).map(function (x) {
      var active = b && x.id === b.id;
      return '<div class="home-bot-row' + (active ? " active" : "") + '">' +
        '<button class="home-bot-switch" type="button" data-home-bot="' + esc(x.id) + '" aria-pressed="' + (active ? "true" : "false") + '">' +
        '<span class="home-bot-name">' + esc(x.name) + '</span>' +
        '<span class="home-bot-eq">' + usd(x.equity) + '</span>' +
        '<span class="home-bot-chg ' + tone(x.pnl) + '">' + pct(x.pnl_pct) + '</span>' +
        '<span class="dot ' + homeStatusDot(x) + '" aria-label="' + esc(botStateLabel(x)) + '"></span>' +
        '</button>' +
        '<a class="home-bot-more" href="#/more/' + encodeURIComponent(x.id) + '" aria-label="More for ' + esc(x.name) + '">\u203a</a>' +
        '</div>';
    }).join("") || '<div class="empty">No bots yet.</div>';
  }
  function renderHome(d) {
    var t = d.total || {};
    document.title = "Paper Bots \u00b7 " + signedUsd(t.pnl);
    statusBlock("", d, null);
    renderChallengeCard(d);
    homeBotId = (resolveHomeBot(d.bots, homeBotId || readHomeBot()) || {}).id || homeBotId;
    if (homeBotId) writeHomeBot(homeBotId);
    var b = renderHomeSelected(d);
    renderHomeBotList(d, b);
  }
  function renderTotals(d) {
    var t = d.total || {};
    renderPool(d);
    renderPortfolioRisk(d);
    renderSavedProfiles(d);
    bigMoney($("total-equity"), t.equity);
    setPill($("total-pnl"), t.pnl, t.pnl_pct);
    setPill($("total-today"), t.today_pnl, t.today_pnl_pct);
    $("total-open").textContent = t.open_positions == null ? "\u2014" : t.open_positions;
    $("total-on").textContent = (t.bots_on == null ? "\u2014" : t.bots_on) + " / " + (t.bots || 0);
    $("total-start").textContent = usd(t.starting, 0);
    $("total-fees").textContent = usd(t.fees_paid);
    $("total-trades").textContent = t.trades == null ? "\u2014" : t.trades;
    if ($("total-updated")) $("total-updated").textContent = d.generated_at ? String(d.generated_at).replace("T", " ").replace("Z", "") + " UTC" : "\u2014";
    chart($("total-chart"), $("total-chart-start"), $("total-chart-end"), d.curve, t.starting, "total");
    scorecardSummary(d);
  }
  function moreRow(href, title, sub) {
    return '<a class="more-row" href="' + esc(href) + '"><span class="more-main"><b>' + esc(title) + '</b>' +
      (sub ? '<span class="more-sub">' + esc(sub) + '</span>' : '') + '</span><span class="more-arrow" aria-hidden="true">\u203a</span></a>';
  }
  function renderMore(d, bid) {
    var b = resolveHomeBot(d.bots, bid);
    var rows = $("more-rows");
    if (!b) {
      if ($("more-title")) $("more-title").textContent = "Bot not found";
      if ($("more-rule")) $("more-rule").textContent = "";
      if (rows) rows.innerHTML = '<div class="empty">Bot not found.</div>';
      return;
    }
    if ($("more-title")) $("more-title").textContent = b.name;
    if ($("more-rule")) $("more-rule").textContent = botRuleLine(b);
    if (!rows) return;
    var id = encodeURIComponent(b.id);
    var out = [];
    out.push(moreRow("#/bot/" + id + "/positions", "Positions and chart", "Open trades, stops, exit plan and manual trade"));
    out.push(moreRow("#/bot/" + id + "/trades", "Trades", "Closed trades and results"));
    out.push(moreRow("#/bot/" + id + "/market", "Market check", "Rules checked on the latest candle"));
    out.push(moreRow("#/bot/" + id + "/news", "News", "Headlines and AI notes"));
    out.push(moreRow("#/bot/" + id + "/log", "Log", "Recent bot messages"));
    out.push(moreRow("#/bot/" + id + "/score", "Scorecard and Gate V2", "Grade, drawdown, trades and fixed rules"));
    out.push(moreRow("#/bot/" + id + "/brain", "Brain", "Shadow decisions; changes nothing"));
    out.push(moreRow("#/bot/" + id + "/backtest", "Backtest", "Run saved settings and read the Gate V2 score card"));
    out.push(moreRow("#/bot/" + id + "/manage", "Settings and control panel", "Edit, restart, calculator check and delete"));
    out.push('<a class="more-row" href="#/hunt"><span class="more-main"><b>HUNT</b>' +
      '<span id="more-hunt-line" class="more-sub">' + esc(huntShortLine(lastHunt)) + '</span></span>' +
      '<span class="more-arrow" aria-hidden="true">\u203a</span></a>');
    if (b.challenge && b.challenge.old_run && b.challenge.old_run.href) {
      out.push(moreRow(b.challenge.old_run.href, "Old run (archive)", "Archived trades, not counted in this run"));
    }
    out.push(moreRow("#/exposure", "Exposure", "Open positions across all bots and pool limits"));
    out.push(moreRow("#/control", "Pool, totals and profiles", "Pool slices, combined equity, saved profiles"));
    var al = d.alerts || {};
    var lr = al.last_result || null;
    var recent = (Array.isArray(al.recent) ? al.recent.slice().reverse() : []).slice(0, 5);
    var lrText = lr ? ((lr.ok ? "Sent" : (lr.skipped ? "Skipped" : "Failed")) +
      (lr.time ? " " + String(lr.time).replace("T", " ").replace("Z", "") + " UTC" : "") +
      (lr.detail ? " - " + lr.detail : "")) : "No alert sent yet (add NOTIFY_WEBHOOK_URL).";
    var alHtml = '<section class="more-alerts" id="more-alerts"><b>Alerts</b>' +
      '<div class="more-sub">Last send result: ' + esc(lrText) + '</div>';
    if (!recent.length) {
      alHtml += '<div class="more-sub">No alerts yet.</div>';
    } else {
      alHtml += '<ul class="alert-list">' + recent.map(function (a) {
        var when = a.time ? String(a.time).replace("T", " ").replace("Z", "") + " UTC" : "";
        var first = String(a.message || "").split("\n").slice(0, 2).join(" / ");
        return '<li><span class="more-sub">' + esc(when + (a.ok ? "" : " (not sent)")) + '</span>' +
          '<span>' + esc(first) + '</span></li>';
      }).join("") + '</ul>';
    }
    alHtml += '</section>';
    out.push(alHtml);
    rows.innerHTML = out.join("");
  }

  function isoToTs(text) {
    if (!text) return 0;
    var t = Date.parse(text);
    return isNaN(t) ? 0 : Math.floor(t / 1000);
  }
  function feedMarks(marks) {
    var pts = [];
    (marks || []).forEach(function (m) {
      var ts = m.ts != null ? Number(m.ts) : isoToTs(m.t);
      var v = Number(m.unrealized_pnl != null ? m.unrealized_pnl : m.pnl);
      if (isFinite(ts) && ts > 0 && isFinite(v)) pts.push({ ts: ts, v: v });
    });
    pts.sort(function (a, b) { return a.ts - b.ts; });
    return pts;
  }
  function sparklineSvg(marks, idx) {
    var pts = feedMarks(marks);
    if (pts.length < 2) return "";
    var W = 140, H = 42, padX = 2, padY = 4;
    var vals = pts.map(function (p) { return p.v; });
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    if (hi === lo) { var p0 = Math.abs(hi) * 0.01 || 1; hi += p0; lo -= p0; }
    var first = pts[0].ts, last = pts[pts.length - 1].ts;
    var x = function (ts) { return padX + (W - padX * 2) * ((ts - first) / (last - first || 1)); };
    var y = function (v) { return padY + (H - padY * 2) * (1 - (v - lo) / (hi - lo)); };
    var endV = vals[vals.length - 1];
    var color = endV >= 0 ? MINT : RED;
    var xy = pts.map(function (p) { return [x(p.ts), y(p.v)]; });
    var line = xy.map(function (c, i) { return (i ? "L" : "M") + c[0].toFixed(1) + " " + c[1].toFixed(1); }).join(" ");
    var bottom = (H - padY).toFixed(1);
    var area = line + " L" + xy[xy.length - 1][0].toFixed(1) + " " + bottom + " L" + xy[0][0].toFixed(1) + " " + bottom + " Z";
    var gid = "sp" + idx + "_" + String(pts.length);
    var svg = '<svg class="sparkline ' + (endV >= 0 ? "up" : "down") + '" viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" role="img" aria-label="Trade profit path">' +
      '<defs><linearGradient id="' + gid + '" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0%" stop-color="' + color + '" stop-opacity="0.26"/>' +
      '<stop offset="100%" stop-color="' + color + '" stop-opacity="0"/>' +
      '</linearGradient></defs>';
    if (lo < 0 && hi > 0) {
      var zy = y(0).toFixed(1);
      svg += '<line x1="' + padX + '" x2="' + (W - padX) + '" y1="' + zy + '" y2="' + zy + '" stroke="#2a2e35" stroke-width="1" stroke-dasharray="2 3"/>';
    }
    svg += '<path d="' + area + '" fill="url(#' + gid + ')"/>' +
      '<path d="' + line + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>' +
      '<circle cx="' + xy[xy.length - 1][0].toFixed(1) + '" cy="' + xy[xy.length - 1][1].toFixed(1) + '" r="2.4" fill="' + color + '"/>' +
      "</svg>";
    return svg;
  }
  function fallbackFeed(d) {
    var items = [];
    (d.bots || []).forEach(function (b) {
      (b.open_positions || []).forEach(function (p) {
        var marks = p.marks || [];
        items.push({ key: "active|" + b.id + "|" + p.pair, bot_id: b.id, bot_name: b.name, market: b.market,
          status: "active", pair: p.pair, side: p.side, leverage: p.leverage, qty: p.qty,
          notional: p.notional, pnl: p.unrealized_pnl, pnl_pct: p.unrealized_pnl_pct,
          entry_price: p.entry_price, entry_time: p.entry_time, exit_price: null, exit_time: null,
          marks: marks, sort_ts: marks.length ? Number(marks[marks.length - 1].ts) : isoToTs(p.entry_time) });
      });
      (b.recent_trades || []).forEach(function (t) {
        items.push({ key: "closed|" + b.id + "|" + (t.id || t.entry_time), bot_id: b.id, bot_name: b.name, market: b.market,
          status: "closed", pair: t.pair, side: t.side, leverage: t.leverage, qty: t.qty,
          notional: Number(t.qty || 0) * Number(t.entry_price || 0), pnl: t.pnl, pnl_pct: t.pnl_pct,
          entry_price: t.entry_price, entry_time: t.entry_time, exit_price: t.exit_price, exit_time: t.exit_time,
          marks: t.marks || [], sort_ts: isoToTs(t.exit_time) });
      });
    });
    items.sort(function (a, c) { return (Number(c.sort_ts) || 0) - (Number(a.sort_ts) || 0); });
    return items;
  }
  function renderActivity(d) {
    var box = $("activity-list");
    if (!box) return;
    var items = (Array.isArray(d.feed) ? d.feed.slice() : fallbackFeed(d));
    items.sort(function (a, c) {
      return (Number(c.sort_ts) || isoToTs(c.exit_time) || isoToTs(c.entry_time) || 0) -
        (Number(a.sort_ts) || isoToTs(a.exit_time) || isoToTs(a.entry_time) || 0);
    });
    if (!items.length) {
      box.innerHTML = '<div class="empty">No trades yet. A trade card appears here when a bot opens or closes a trade. A bot with no trades stays empty.</div>';
      return;
    }
    var botsById = {};
    (d.bots || []).forEach(function (b) { botsById[b.id] = b; });
    box.innerHTML = items.map(function (item, idx) {
      var b = botsById[item.bot_id] || {};
      var side = item.side === "short" ? "SHORT" : "LONG";
      var status = item.status === "active" ? "Active" : "Closed";
      var ts = Number(item.sort_ts) || isoToTs(item.exit_time) || isoToTs(item.entry_time) || 0;
      var when = ts ? ago(ts) : "time unknown";
      var lev = Number(item.leverage || 1);
      var size = item.notional != null ? Number(item.notional) : Number(item.qty || 0) * Number(item.entry_price || 0);
      var pnl = Number(item.pnl);
      var pnlTone = tone(pnl);
      var spark = sparklineSvg(item.marks, idx);
      var lc = b.last_check;
      var staleHtml = "";
      if (!lc || !lc.ts || (Date.now() / 1000 - lc.ts) > STALE_MINUTES * 60) {
        staleHtml = '<div class="feed-stale">Last checked ' + esc(lc && lc.ts ? ago(lc.ts) : "never") + "</div>";
      }
      var pair = item.pair || "\u2014";
      return '<a class="feed-card ' + (item.status === "active" ? "is-active" : "is-closed") + '" href="#/bot/' + encodeURIComponent(item.bot_id) + '" data-status="' + esc(item.status) + '" data-side="' + esc(item.side || "long") + '">' +
        '<div class="feed-top">' +
          '<span class="mkt-icon ' + esc(item.market || b.market || "") + '">' + esc(mktGlyph(item.market || b.market)) + "</span>" +
          '<span class="feed-who"><span class="feed-bot">' + esc(item.bot_name || b.name || item.bot_id) + '</span>' +
          '<span class="feed-time">' + esc(when) + "</span></span>" +
          (item.manual ? '<span class="tag manual">Manual</span>' : "") +
          '<span class="feed-status ' + (item.status === "active" ? "active" : "closed") + '">' + status + "</span>" +
        "</div>" +
        '<div class="feed-asset-row"><span class="feed-ticker">' + esc(pair) + "</span>" +
          '<span class="side-pill ' + (item.side === "short" ? "short" : "long") + '">' + side + "</span>" +
          '<span class="mini-pill lev-pill">' + esc(lev + "x") + "</span>" +
          '<span class="feed-size">Size ' + esc(usd(size)) + "</span></div>" +
        '<div class="feed-pnl-row"><span class="feed-pnl mono ' + pnlTone + '">' + esc(signedUsd(pnl)) + "</span>" +
          '<span class="change-pill ' + pnlTone + '">' + esc(pct(item.pnl_pct)) + "</span></div>" +
        (spark ? '<div class="feed-spark">' + spark + "</div>" : "") +
        staleHtml +
        "</a>";
    }).join("");
  }

  function trimLev(value) {
    return Number(value || 1).toFixed(2).replace(/\.00$/, "").replace(/(\.\d)0$/, "$1");
  }
  function baseCoin(pair) {
    return String(pair || "").split("/")[0] || "coin";
  }
  function riskSettingSentence(c) {
    return c.risk_mode === "usd" ? usd(c.risk_setting) : (Number(c.risk_setting || 0) * 100).toFixed(2) + "%";
  }
  function stopLossSentence(c, equity) {
    return "If the stop is hit you lose " + usd(c.risk_amount) + " (" + Number(c.risk_pct || 0).toFixed(2) + "% of your " + usd(equity, 0) + ")";
  }
  function stopBuildSentence(c, market) {
    var base = baseCoin(c.pair);
    var move = Number(c.stop_distance || 0);
    var sizeMove = Number(c.qty || 0) * move;
    return "Position size " + qty(c.qty) + " " + base + " x stop distance " + price(move, market) + " = " + usd(sizeMove) +
      ", + " + usd(c.round_trip_fee) + " round-trip fee and slippage = " + usd(c.risk_amount);
  }
  function stopMoveDetail(c, market) {
    return "stop move on 1 " + baseCoin(c.pair) + ": " + price(c.stop_distance, market) + " (" +
      (c.stop_distance_pct == null ? "\u2014" : Number(c.stop_distance_pct).toFixed(2) + "%") + ")";
  }
  function cappedLeverageNote(c) {
    if (c.risk_planned == null || c.risk_amount == null) return "";
    var planned = Number(c.risk_planned), actual = Number(c.risk_amount);
    if (!isFinite(planned) || !isFinite(actual) || actual >= planned - 0.005) return "";
    return "At " + trimLev(c.leverage_used) + "x leverage the largest position is " + usd(c.notional) +
      ", so this trade risks " + Number(c.risk_pct || 0).toFixed(2) + "% of equity. Your setting is " + riskSettingSentence(c) + ".";
  }

  // ---------------------------------------------------------------------
  // Manual paper trade panel (one per bot, under the position card)
  // ---------------------------------------------------------------------
  var manualForms = {}, manualStatus = {};

  function manualBot(bid) {
    bid = bid || currentBotId;
    if (!lastData || !bid) return null;
    return (lastData.bots || []).filter(function (x) { return x.id === bid; })[0] || null;
  }
  function getManualForm(b) {
    if (!manualForms[b.id]) {
      manualForms[b.id] = { pair: (b.symbols || [])[0] || "", mode: "risk", risk: "1", notional: "",
                             stop: "", target: "", pendingSide: null };
    }
    return manualForms[b.id];
  }
  function manualPrice(b, pair) {
    var checks = b.market_checks || [];
    for (var i = 0; i < checks.length; i++) {
      if (checks[i].pair === pair && Number(checks[i].price) > 0) return Number(checks[i].price);
    }
    var positions = b.open_positions || [];
    for (var j = 0; j < positions.length; j++) {
      if (positions[j].pair === pair && Number(positions[j].last_price) > 0) return Number(positions[j].last_price);
    }
    var hist = (b.price_history || {})[pair] || [];
    if (hist.length) return Number(hist[hist.length - 1].p) || 0;
    return 0;
  }
  function manualSlippageBps(b, pair) {
    var st = b.settings || {};
    if (st.slippage_mode !== "measured") return 0;
    var by = st.slippage_by_symbol_bps || {};
    if (by[pair] != null) return Number(by[pair]);
    return Number(st.slippage_bps == null ? 1.55 : st.slippage_bps);
  }
  function manualCalc(b, side) {
    var f = getManualForm(b);
    var st = b.settings || {};
    var pair = f.pair || (b.symbols || [])[0] || "";
    if ((b.symbols || []).indexOf(pair) < 0) {
      return { ok: false, reason: pair + " is not one of this bot's pairs." };
    }
    var open = (b.open_positions || []).filter(function (p) { return p.manual; });
    if (open.length) return { ok: false, reason: "A manual trade is already open for this bot. Close it before opening another one." };
    var px = manualPrice(b, pair);
    if (!px || px <= 0) return { ok: false, reason: "No current price for " + pair + ". Run a market check first." };
    var eq = Number(b.pool_member ? b.slice_equity : b.equity) || 0;
    var cash = Number(b.pool_member ? b.slice_cash : b.cash) || 0;
    if (b.pool_member && (eq <= 0 || cash <= 0)) {
      return { ok: false, reason: "Blocked by the bot's pool slice (" + usd(b.pool_slice, 0) + "): slice equity " + usd(eq) + ", slice cash " + usd(cash) + ". Add more slice or free a slice first." };
    }
    if (eq <= 0 || cash <= 0) {
      return { ok: false, reason: "Blocked by the bot's wallet: equity " + usd(eq) + ", cash " + usd(cash) + ". There is no money to trade." };
    }
    var riskPct = f.mode === "risk" ? Number(f.risk) : null;
    var notionalReq = f.mode === "notional" ? Number(f.notional) : null;
    var stop = f.stop === "" || f.stop == null ? null : Number(f.stop);
    var target = f.target === "" || f.target == null ? null : Number(f.target);
    if (f.mode === "risk") {
      if (!isFinite(riskPct) || riskPct <= 0) return { ok: false, reason: "Enter a risk percent greater than zero." };
      if (stop == null || !isFinite(stop)) return { ok: false, reason: "A stop price is required when you size by risk percent." };
    } else {
      if (!isFinite(notionalReq) || notionalReq <= 0) return { ok: false, reason: "Enter a notional amount greater than zero." };
    }
    if (stop != null) {
      if (!isFinite(stop) || stop <= 0) return { ok: false, reason: "Stop price must be a positive number." };
      if (side === "long" && stop >= px) return { ok: false, reason: "Stop price must be below the current price for a long (Buy)." };
      if (side === "short" && stop <= px) return { ok: false, reason: "Stop price must be above the current price for a short (Sell)." };
    }
    if (target != null) {
      if (!isFinite(target) || target <= 0) return { ok: false, reason: "Target price must be a positive number." };
      if (side === "long" && target <= px) return { ok: false, reason: "Target price must be above the current price for a long (Buy)." };
      if (side === "short" && target >= px) return { ok: false, reason: "Target price must be below the current price for a short (Sell)." };
    }
    var taker = Number(st.taker_fee_pct == null ? 0.10 : st.taker_fee_pct) / 100.0;
    var slipBps = manualSlippageBps(b, pair);
    var slip = slipBps / 10000.0;
    var fill = side === "long" ? px * (1.0 + slip) : px * (1.0 - slip);
    var notionalMode = f.mode === "notional";
    var actualStop = stop, calcStop = stop, riskMode, riskValue, desiredQty = null;
    if (notionalMode) {
      desiredQty = PositionCalculator.floorQty(notionalReq / fill);
      if (desiredQty <= 0) return { ok: false, reason: "Notional amount is too small for one whole unit at this price." };
      if (calcStop == null) calcStop = side === "long" ? fill * 0.90 : fill * 1.10;
      var sign = side === "long" ? 1.0 : -1.0;
      var stopFill = calcStop * (1.0 - slip * sign);
      var lossPerUnit = Math.abs(fill - stopFill) + fill * taker + stopFill * taker;
      riskMode = "pct"; riskValue = (desiredQty * lossPerUnit / eq) || 0;
    } else {
      riskMode = "pct"; riskValue = riskPct / 100.0;
    }
    var calc = PositionCalculator.calcTrade({
      equity: eq, cash: cash, entry: fill, stop: calcStop, feeRate: taker, side: side,
      leverage: Number(b.leverage || 1), leverageMax: Number(b.leverage_max || b.leverage || 1),
      riskMode: riskMode, riskValue: riskValue, exitSlippage: slip, exitFeeRate: taker, pair: pair
    });
    if (calc.bracket_capped) {
      return { ok: false, reason: "Blocked by the Binance bracket cap: at this notional the bracket max leverage is " + Number(calc.bracket_max_leverage || 1).toFixed(0) + "x (the bot allows " + Number(b.leverage || 1) + "x), so this manual size cannot be placed.", calc: calc };
    }
    if (calc.skip) {
      var reason = calc.reason || "The calculator skipped this trade.";
      if (calc.skip_code === "margin_short") reason = (b.pool_member ? "Blocked by the bot's pool slice (" + usd(b.pool_slice, 0) + "): " : "Blocked by the bot's wallet: ") + reason;
      return { ok: false, reason: reason, calc: calc };
    }
    return {
      ok: true, calc: calc, pair: pair, side: side, price: px, entry_fill: fill, stop: actualStop,
      target: target, mode: f.mode, risk_pct: riskPct, notional_request: notionalReq,
      synthetic_stop: notionalMode && actualStop == null,
      expected_loss: actualStop != null ? Number(calc.risk_after) : null,
      fee_rate: taker, slippage_bps: slipBps,
      equity: eq, cash: cash, pool_slice: b.pool_slice, pool_member: !!b.pool_member
    };
  }
  function manualPreviewHtml(b, res, side) {
    if (!res.ok) {
      return '<div class="manual-preview manual-skip"><p class="reason"><b>Must be skipped:</b> ' + esc(res.reason) + '</p>' +
        '<p class="small muted">No order is sent. Adjust the pair, size or stop, or free a slice.</p></div>';
    }
    var c = res.calc;
    var worst = res.expected_loss != null
      ? usd(res.expected_loss) + " (" + Number(c.risk_pct || 0).toFixed(2) + "% of " + usd(res.equity, 0) + ")"
      : "No stop set: worst case is the liquidation price";
    var liq = c.liquidation_price ? price(c.liquidation_price, b.market) : "None at 1x";
    return '<div class="manual-preview">' +
      '<div class="kv"><span>Exact size</span><b>' + qty(c.qty) + " " + esc((res.pair || "").split("/")[0]) + " (" + usd(c.notional) + ")</b></div>" +
      '<div class="kv"><span>Margin</span><b>' + usd(c.margin) + " at " + trimLev(c.leverage_used) + "x</b></div>" +
      '<div class="kv"><span>Expected loss at stop</span><b>' + esc(worst) + "</b></div>" +
      '<div class="kv"><span>Fee (entry / round trip)</span><b>' + usd(c.entry_fee) + " / " + usd(c.round_trip_fee) + " + slippage " + Number(res.slippage_bps).toFixed(2) + " bps</b></div>" +
      '<div class="kv"><span>Liquidation price (paper est.)</span><b>' + esc(liq) + "</b></div>" +
      (res.stop != null ? '<div class="kv"><span>Stop</span><b>' + price(res.stop, b.market) + "</b></div>" : '<div class="kv"><span>Stop</span><b>Optional: none set</b></div>') +
      (res.target != null ? '<div class="kv"><span>Target</span><b>' + price(res.target, b.market) + "</b></div>" : "") +
      (c.bracket_capped ? '<p class="calc-cap-note">Bracket cap cuts leverage.</p>' : "") +
      '</div>';
  }
  function manualConfirmHtml(b, res, side) {
    var word = side === "long" ? "Buy (long)" : "Sell (short)";
    var worst = res.expected_loss != null ? usd(res.expected_loss) : "liquidation at " + (res.calc.liquidation_price ? price(res.calc.liquidation_price, b.market) : "1x (none)");
    return '<p><b>Confirm manual ' + esc(word) + '</b> on ' + esc(res.pair) + '</p>' +
      '<p class="manual-confirm-line">Size ' + usd(res.calc.notional) + " (" + qty(res.calc.qty) + ") · Margin " + usd(res.calc.margin) + " · Worst case " + esc(worst) + "</p>" +
      '<p class="small muted">Paper only. Tap confirm to place it now at about ' + price(res.price, b.market) + ' (live paper price on the server).</p>' +
      '<div class="manual-buttons"><button id="manual-confirm-btn" class="btn primary" type="button">Confirm ' + esc(word) + ' (tap 2)</button>' +
      '<button id="manual-cancel-btn" class="btn" type="button">Cancel</button></div>';
  }
  function manualPositionCard(p, b) {
    var isShort = p.side === "short";
    var liqRows = "";
    if (p.liquidation_price) {
      liqRows = '<div class="kv stop"><span>Liquidation price (paper est.)</span><b>' + price(p.liquidation_price, b.market) + "</b></div>" +
        '<div class="kv dist"><span>Distance to liquidation</span><b>' + Number(p.distance_to_liquidation_pct).toFixed(2) + "%</b></div>";
    }
    return '<article class="pos manual-pos">' +
      '<div class="pos-head"><span class="pos-pair">' + esc(p.pair) + ' <span class="tag manual">Manual</span> <span class="tag ' + (isShort ? "sell" : "buy") + '">' + (isShort ? "SHORT" : "LONG") + '</span></span>' +
      '<span class="pos-pnl ' + tone(p.unrealized_pnl) + '">' + signedUsd(p.unrealized_pnl) + " (" + pct(p.unrealized_pnl_pct) + ")</span></div>" +
      '<div class="kv"><span>Leverage</span><b>' + Number(p.leverage || 1) + "x</b></div>" +
      '<div class="kv"><span>Position size</span><b>' + usd(p.notional) + "</b></div>" +
      '<div class="kv"><span>Margin used</span><b>' + usd(p.margin_used) + "</b></div>" +
      liqRows +
      '<div class="kv"><span>' + (isShort ? "Sold short at" : "Bought at") + '</span><b>' + price(p.entry_price, b.market) + "</b></div>" +
      '<div class="kv"><span>Last price</span><b>' + price(p.last_price, b.market) + "</b></div>" +
      '<div class="kv"><span>Amount</span><b>' + qty(p.qty) + " (" + usd(p.notional) + ")</b></div>" +
      '<div class="kv"><span>Opened</span><b>' + shortTime(p.entry_time) + "</b></div>" +
      (p.manual_has_stop && p.stop_price != null
        ? '<div class="kv stop"><span>Manual stop</span><b>' + price(p.stop_price, b.market) + "</b></div>"
        : '<div class="kv"><span>Manual stop</span><b>No stop set</b></div>') +
      (p.take_profit != null ? '<div class="kv"><span>Manual target</span><b>' + price(p.take_profit, b.market) + "</b></div>" : "") +
      (p.expected_loss != null ? '<div class="kv"><span>Expected loss at stop</span><b>' + usd(p.expected_loss) + "</b></div>" : "") +
      '<div class="kv"><span>Entry fee</span><b>' + usd(p.entry_fee) + "</b></div>" +
      '<p class="reason"><b>Why:</b> manual paper trade on top of this bot\'s own rule. It is separate from the bot\'s strategy stats and scorecard. Close it in the Manual trade panel below.</p></article>';
  }
  function syncManualInputs(b) {
    var f = getManualForm(b);
    if ($("manual-pair") && (b.symbols || []).indexOf($("manual-pair").value) >= 0) f.pair = $("manual-pair").value;
    if ($("manual-mode")) f.mode = $("manual-mode").value === "notional" ? "notional" : "risk";
    if ($("manual-risk")) f.risk = $("manual-risk").value;
    if ($("manual-notional")) f.notional = $("manual-notional").value;
    if ($("manual-stop")) f.stop = $("manual-stop").value;
    if ($("manual-target")) f.target = $("manual-target").value;
    return f;
  }
  function renderManual(b) {
    if (!b || !$("bot-manual-card")) return;
    var f = getManualForm(b);
    var stEl = $("manual-stats");
    if (stEl) {
      var ms = b.manual_stats || {};
      var wr = ms.win_rate_pct == null ? "\u2014" : Number(ms.win_rate_pct).toFixed(1) + "%";
      stEl.innerHTML = '<span><span class="label">Manual trades</span> <b>' + esc(ms.trades == null ? 0 : ms.trades) + '</b></span>' +
        '<span><span class="label">Win rate</span> <b>' + esc(wr) + '</b></span>' +
        '<span><span class="label">Net P/L</span> <b class="' + tone(ms.net_pnl || 0) + '">' + signedUsd(ms.net_pnl || 0) + '</b></span>' +
        ((ms.open_positions || 0) ? '<span><span class="label">Open</span> <b>' + esc(ms.open_positions) + '</b></span>' : "");
    }
    var pairSel = $("manual-pair");
    if (pairSel) {
      if (pairSel.getAttribute("data-bot") !== b.id) {
        var syms = b.symbols || [];
        pairSel.innerHTML = syms.map(function (s) { return '<option value="' + esc(s) + '">' + esc(s) + '</option>'; }).join("");
        pairSel.setAttribute("data-bot", b.id);
      }
      if (document.activeElement !== pairSel) pairSel.value = f.pair;
    }
    var modeSel = $("manual-mode");
    if (modeSel && document.activeElement !== modeSel) modeSel.value = f.mode;
    if ($("manual-risk") && document.activeElement !== $("manual-risk")) $("manual-risk").value = f.risk;
    if ($("manual-notional") && document.activeElement !== $("manual-notional")) $("manual-notional").value = f.notional;
    if ($("manual-stop") && document.activeElement !== $("manual-stop")) $("manual-stop").value = f.stop;
    if ($("manual-target") && document.activeElement !== $("manual-target")) $("manual-target").value = f.target;
    if ($("manual-risk-label")) $("manual-risk-label").className = f.mode === "risk" ? "" : "hidden";
    if ($("manual-notional-label")) $("manual-notional-label").className = f.mode === "notional" ? "" : "hidden";
    var previewEl = $("manual-preview");
    var confirmEl = $("manual-confirm");
    var formEl = $("manual-form");
    var openEl = $("bot-manual-open");
    var open = (b.open_positions || []).filter(function (p) { return p.manual; });
    if (open.length) {
      var p = open[0];
      if (formEl) formEl.className = "hidden";
      if (openEl) {
        openEl.className = "manual-open";
        openEl.innerHTML = '<p><b>A manual ' + (p.side === "short" ? "short" : "long") + ' is already open on ' + esc(p.pair) + '.</b> Only one manual trade per bot. Close it before opening another.</p>' +
          '<div class="kv"><span>Size</span><b>' + qty(p.qty) + " (" + usd(p.notional) + ")</b></div>" +
          '<div class="kv"><span>Margin</span><b>' + usd(p.margin_used) + "</b></div>" +
          '<div class="kv"><span>Unrealized P/L</span><b class="' + tone(p.unrealized_pnl) + '">' + signedUsd(p.unrealized_pnl) + "</b></div>" +
          (p.stop_price != null ? '<div class="kv"><span>Manual stop</span><b>' + price(p.stop_price, b.market) + "</b></div>" : '<div class="kv"><span>Manual stop</span><b>No stop set</b></div>') +
          (p.take_profit != null ? '<div class="kv"><span>Manual target</span><b>' + price(p.take_profit, b.market) + "</b></div>" : "") +
          '<div class="manual-buttons"><button id="manual-close" class="btn danger" type="button">Close manual trade</button></div>';
      }
      if (previewEl) previewEl.innerHTML = "";
      if (confirmEl) { confirmEl.className = "manual-confirm hidden"; confirmEl.innerHTML = ""; }
      f.pendingSide = null;
    } else {
      if (formEl) formEl.className = "";
      if (openEl) { openEl.className = "hidden"; openEl.innerHTML = ""; }
      var side = f.pendingSide || "long";
      var res = manualCalc(b, side);
      if (previewEl) previewEl.innerHTML = manualPreviewHtml(b, res, f.pendingSide || "long");
      if (confirmEl) {
        if (f.pendingSide && res.ok) {
          confirmEl.className = "manual-confirm";
          confirmEl.innerHTML = manualConfirmHtml(b, res, f.pendingSide);
          var cbtn = $("manual-confirm-btn");
          if (cbtn) cbtn.addEventListener("click", function () { confirmManualTrade(b.id); });
          var xbtn = $("manual-cancel-btn");
          if (xbtn) xbtn.addEventListener("click", function () { f.pendingSide = null; manualStatus[b.id] = { text: "", bad: false }; renderManual(b); });
        } else {
          confirmEl.className = "manual-confirm hidden";
          confirmEl.innerHTML = "";
        }
      }
    }
    var status = manualStatus[b.id];
    var resEl = $("manual-result");
    if (resEl) {
      resEl.textContent = status && status.text ? status.text : "";
      resEl.className = "refresh-result small" + (status && status.bad ? " bad" : "");
    }
  }
  function setManualStatus(bid, text, bad) {
    manualStatus[bid] = { text: text || "", bad: !!bad };
    var b = manualBot(bid);
    if (b) renderManual(b);
  }
  function pollManualResult(bid, beforeCreated, attempt) {
    attempt = attempt || 0;
    setTimeout(function () {
      fetchFresh().then(function (d) {
        var nb = (d.bots || []).filter(function (x) { return x.id === bid; })[0];
        var mr = nb && nb.manual_result;
        if (mr && mr.created_at && mr.created_at !== beforeCreated) {
          manualStatus[bid] = { text: mr.message || (mr.ok ? "Manual trade done." : (mr.reason || "Manual trade skipped.")), bad: !mr.ok };
          var f = manualForms[bid];
          if (f && mr.ok) f.pendingSide = null;
          render(d);
          return;
        }
        if (attempt >= 28) {
          manualStatus[bid] = { text: "The trade did not finish in time. Check the bot log or Refresh now and try again.", bad: true };
          var b = manualBot(bid);
          if (b) renderManual(b);
          return;
        }
        pollManualResult(bid, beforeCreated, attempt + 1);
      }).catch(function () {
        if (attempt >= 28) {
          manualStatus[bid] = { text: "Could not fetch the trade result. Tap Refresh now.", bad: true };
          var b = manualBot(bid);
          if (b) renderManual(b);
          return;
        }
        pollManualResult(bid, beforeCreated, attempt + 1);
      });
    }, 2500);
  }
  function dispatchManualTrade(b, inputs, pendingText) {
    var before = b.manual_result && b.manual_result.created_at ? b.manual_result.created_at : "";
    setManualStatus(b.id, pendingText, false);
    ghDispatchWorkflow("manual-trade.yml", inputs).then(function () {
      pollManualResult(b.id, before, 0);
    }).catch(function (e) {
      setManualStatus(b.id, "Could not start the manual trade: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }
  function firstManualTap(side) {
    var b = manualBot();
    if (!b) return;
    var f = syncManualInputs(b);
    var res = manualCalc(b, side);
    if (!res.ok) {
      f.pendingSide = null;
      setManualStatus(b.id, res.reason, true);
      return;
    }
    f.pendingSide = side;
    manualStatus[b.id] = { text: "", bad: false };
    renderManual(b);
  }
  function confirmManualTrade(bid) {
    var b = manualBot(bid);
    if (!b) return;
    var f = syncManualInputs(b);
    var side = f.pendingSide;
    if (!side) return;
    var res = manualCalc(b, side);
    if (!res.ok) { f.pendingSide = null; setManualStatus(b.id, res.reason, true); return; }
    var inputs = { bot_id: b.id, action: side === "long" ? "buy" : "sell", pair: res.pair };
    if (res.mode === "notional") inputs.notional = String(f.notional); else inputs.risk_pct = String(f.risk);
    if (f.stop !== "" && f.stop != null) inputs.stop = String(f.stop);
    if (f.target !== "" && f.target != null) inputs.target = String(f.target);
    f.pendingSide = null;
    dispatchManualTrade(b, inputs, "Sending manual " + (side === "long" ? "Buy" : "Sell") + " for " + res.pair + " to the server...");
  }
  function closeManualTradeTap() {
    var b = manualBot();
    if (!b) return;
    dispatchManualTrade(b, { bot_id: b.id, action: "close", trigger: "close_button" }, "Sending manual Close for " + b.name + " to the server...");
  }
  function initManual() {
    ["manual-pair", "manual-mode", "manual-risk", "manual-notional", "manual-stop", "manual-target"].forEach(function (id) {
      var el = $(id);
      if (!el) return;
      var handler = function () {
        var b = manualBot();
        if (!b) return;
        var f = syncManualInputs(b);
        if (id === "manual-pair" || id === "manual-mode" || id === "manual-risk" || id === "manual-notional" || id === "manual-stop" || id === "manual-target") f.pendingSide = null;
        manualStatus[b.id] = { text: "", bad: false };
        renderManual(b);
      };
      el.addEventListener("input", handler);
      el.addEventListener("change", handler);
    });
    if ($("manual-buy")) $("manual-buy").addEventListener("click", function () { firstManualTap("long"); });
    if ($("manual-sell")) $("manual-sell").addEventListener("click", function () { firstManualTap("short"); });
  }

  function renderCalculator(b) {
    var box = $("bot-calc");
    if (!box) { return; }
    var c = b.calculator;
    if (!c) {
      box.innerHTML = '<div class="empty">The loss calculator shows when this bot has an open position, or for a day trading bot after its first market check.</div>';
      return;
    }
    var isShort = c.side === "short";
    var head = '<div class="pos-head"><span class="pos-pair">' + esc(c.pair || "") + ' <span class="tag ' + (isShort ? "sell" : "info") + '">' +
      (isShort ? "SHORT" : "LONG") + ' \u00b7 ' + (c.kind === "position" ? "OPEN POSITION" : "NEXT TRADE EXAMPLE") + '</span></span></div>';
    if (c.skip) {
      box.innerHTML = '<article class="pos">' + head +
        '<div class="kv"><span>Money planned at risk</span><b>' + usd(c.risk_planned) + '</b></div>' +
        '<p class="reason">Trade skipped: ' + esc(c.reason || "the size after the cuts would be zero") + '</p></article>';
      return;
    }
    var blame = "";
    if (c.kind === "example") {
      blame = '<p class="reason">Example: this is what the calculator gives if the next ' + (isShort ? "short" : "long") +
        ' signal fires at the current price. It is not an order.</p>';
    }
    var cst = b.settings || {};
    var cm = cst.maker_fee_pct == null ? 0.10 : cst.maker_fee_pct;
    var ct = cst.taker_fee_pct == null ? 0.10 : cst.taker_fee_pct;
    var feeMode = c.fee_mode === "maker"
      ? "maker entry " + Number(cm).toFixed(2) + "% + taker exit " + Number(ct).toFixed(2) + "% + slippage"
      : "taker entry " + Number(ct).toFixed(2) + "% + taker exit " + Number(ct).toFixed(2) + "% + slippage";
    var liqRow = "";
    if (c.liquidation_price) {
      liqRow = '<div class="kv stop"><span>Liquidation price (paper est.)</span><b>' + price(c.liquidation_price, b.market) + '</b></div>' +
        '<div class="kv dist"><span>Distance to liquidation</span><b>' + (c.liq_distance_pct == null ? "\u2014" : Number(c.liq_distance_pct).toFixed(2) + "%") +
        (c.liq_gap ? " (" + Number(c.liq_gap).toFixed(1) + "x the stop distance)" : "") + '</b></div>';
    }
    var worst = '<div class="calc-worst"><span class="calc-worst-label">Worst case if the stop is hit</span><b>' +
      stopLossSentence(c, b.equity) + '</b></div>';
    var build = '<p class="calc-build">' + esc(stopBuildSentence(c, b.market)) + '</p>';
    var detail = '<p class="calc-detail">' + esc(stopMoveDetail(c, b.market)) + '</p>';
    var capNoteText = cappedLeverageNote(c);
    var capNote = capNoteText ? '<p class="calc-cap-note">' + esc(capNoteText) + '</p>' : "";
    box.innerHTML = '<article class="pos">' + head + blame + worst + build + detail + capNote +
      '<div class="kv"><span>Entry price</span><b>' + price(c.entry, b.market) + '</b></div>' +
      '<div class="kv stop"><span>Stop price</span><b>' + price(c.stop, b.market) + '</b></div>' +
      '<div class="kv"><span>Position size</span><b>' + qty(c.qty) + ' (' + usd(c.notional) + ')</b></div>' +
      '<div class="kv"><span>Margin used</span><b>' + usd(c.margin) + '</b></div>' +
      '<div class="kv"><span>Leverage used</span><b>' + Number(c.leverage_used || 1) + 'x (set ' + Number(c.leverage_set || 1) + 'x, ceiling ' + Number(c.leverage_max || 5) + 'x)</b></div>' +
      liqRow +
      '<div class="kv"><span>Round-trip fee</span><b>' + usd(c.round_trip_fee) + ' (' + feeMode + ')</b></div>' +
      '<div class="kv"><span>Funding (paper est.)</span><b>' + usd(c.funding_est_per_day) + ' per day at ' + Number(c.funding_rate_annual_pct || 8).toFixed(0) + '% a year on the borrowed part</b></div>' +
      (isShort && c.borrow_rate_daily_pct ? '<div class="kv"><span>Borrow cost (paper assumption)</span><b>' + usd(c.borrow_est_per_day) + ' per day at ' + Number(c.borrow_rate_daily_pct).toFixed(2) + '% of the short notional per day (about ' + (Number(c.borrow_rate_daily_pct) * 365).toFixed(2) + '% a year). Not a real borrow rate.</b></div>' : '') +
      (c.exit_plan_lines && c.exit_plan_lines.length
        ? '<div class="kv exit-plan"><span>Exit plan</span><b>' + c.exit_plan_lines.map(function (line) { return esc(line); }).join('<br>') + '</b></div>' +
          (c.exit_level != null ? '<div class="kv"><span>Level the bot is watching now</span><b>' + price(c.exit_level, b.market) + ' (' + (c.exit_plan ? c.exit_plan.exit_ma : '') + '-bar average on closed ' + esc(c.exit_plan ? c.exit_plan.timeframe : b.timeframe) + ' candles)</b></div>' : '')
        : '') +
      '</article>';
  }

  var ASSET_RANGE_SECONDS = { "1D": 86400, "1W": 604800, "1M": 2592000, "1Y": 31536000 };
  var assetState = { key: null, range: null, mode: "line", showMarks: true };
  var assetIndexPromise = null;
  var assetSeriesCache = {};
  var assetRenderSeq = 0;
  var currentAssetBot = null;
  var currentAssetData = null;
  var assetPlot = null;
  var assetRuler = { active: false, dragging: false, start: null, end: null };
  var tvWidgetKey = null;

  function assetKey(b) { return String(b.id || "") + "|" + String((b.symbols || [])[0] || ""); }
  function livePricePoints(b, pair) {
    var pts = [];
    var hist = (b.price_history || {})[pair] || [];
    hist.forEach(function (p) {
      var ts = p.ts != null ? Number(p.ts) : isoToTs(p.t);
      var val = Number(p.p != null ? p.p : p.price);
      if (isFinite(ts) && ts > 0 && isFinite(val) && val > 0) pts.push({ ts: ts, p: val, t: p.t });
    });
    if (pts.length < 2) {
      (b.open_positions || []).forEach(function (pos) {
        if (pos.pair !== pair) return;
        (pos.marks || []).forEach(function (m) {
          var ts = m.ts != null ? Number(m.ts) : isoToTs(m.t);
          var val = Number(m.price);
          if (isFinite(ts) && ts > 0 && isFinite(val) && val > 0) pts.push({ ts: ts, p: val, t: m.t });
        });
      });
    }
    pts.sort(function (a, c) { return a.ts - c.ts; });
    var out = [];
    pts.forEach(function (p) { if (!out.length || out[out.length - 1].ts !== p.ts) out.push(p); });
    return out;
  }
  function currentAssetPrice(b, pair, live) {
    if (live && live.length) return live[live.length - 1].p;
    var checks = b.market_checks || [];
    for (var i = 0; i < checks.length; i++) {
      if (checks[i].pair === pair && checks[i].price != null) return Number(checks[i].price);
    }
    var opens = b.open_positions || [];
    for (var j = 0; j < opens.length; j++) {
      if (opens[j].pair === pair) return Number(opens[j].last_price != null ? opens[j].last_price : opens[j].entry_price);
    }
    return null;
  }
  function priceChangeInfo(points) {
    if (!points || points.length < 2) return { pct: null, label: "Past minute \u00b7 no live data yet" };
    var latest = points[points.length - 1];
    var ref = null;
    for (var i = points.length - 2; i >= 0; i--) {
      var age = latest.ts - points[i].ts;
      if (age >= 55 && age <= 95) { ref = points[i]; break; }
    }
    var minute = !!ref;
    if (!ref) ref = points[points.length - 2];
    var gap = Math.max(0, latest.ts - ref.ts);
    if (!ref.p || ref.p <= 0) return { pct: null, label: "Past minute \u00b7 no live data yet" };
    var pctVal = (latest.p / ref.p - 1) * 100;
    var label;
    if (minute) label = "Past minute";
    else if (gap < 3600) label = "Since last check (" + Math.max(1, Math.round(gap / 60)) + "m)";
    else label = "Since last check (" + Math.round(gap / 3600) + "h)";
    return { pct: pctVal, label: label };
  }
  function assetAxis(v, market) {
    var n = Number(v);
    if (!isFinite(n)) return "";
    if (market === "forex") return n.toFixed(5);
    var a = Math.abs(n);
    if (a >= 10000) return "$" + (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
    if (a >= 100) return "$" + n.toFixed(0);
    if (a >= 1) return "$" + n.toFixed(2);
    return "$" + n.toFixed(4);
  }
  function assetTagPrice(v, market) {
    var n = Number(v);
    if (!isFinite(n)) return "\u2014";
    if (market === "forex") return n.toFixed(5);
    if (Math.abs(n) >= 1) return "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return "$" + n.toFixed(4);
  }
  function shortTs(ts) {
    if (ts == null || !isFinite(Number(ts))) return "\u2014";
    return shortTime(new Date(Number(ts) * 1000).toISOString());
  }
  function loadAssetIndex() {
    if (!assetIndexPromise) {
      assetIndexPromise = fetch("data/backtest/index.json?t=" + Date.now(), { cache: "no-store" })
        .then(function (res) { if (!res.ok) throw new Error("HTTP " + res.status); return res.json(); })
        .catch(function () { return null; });
    }
    return assetIndexPromise;
  }
  function chooseAssetSeries(index, b) {
    var symbol = (b.symbols || [])[0];
    if (!index || !index.series || !symbol) return null;
    var ids = Object.keys(index.series).filter(function (sid) { return index.series[sid].symbol === symbol; });
    if (!ids.length) return null;
    var want = b.timeframe || (b.settings && b.settings.timeframe) || "4h";
    for (var i = 0; i < ids.length; i++) {
      if (index.series[ids[i]].tf === want) return index.series[ids[i]];
    }
    var order = ["1h", "4h", "1d", "15m"];
    for (var oi = 0; oi < order.length; oi++) {
      for (var j = 0; j < ids.length; j++) {
        if (index.series[ids[j]].tf === order[oi]) return index.series[ids[j]];
      }
    }
    return index.series[ids[0]];
  }
  function loadAssetBars(meta) {
    if (!meta || !meta.file) return Promise.resolve(null);
    if (!assetSeriesCache[meta.file]) {
      if (typeof window.BT === "undefined" || !window.BT.decodeSeries || typeof fetch === "undefined") {
        assetSeriesCache[meta.file] = Promise.resolve(null);
      } else {
        assetSeriesCache[meta.file] = fetch("data/backtest/" + meta.file + "?t=" + Date.now(), { cache: "no-store" })
          .then(function (res) { if (!res.ok) throw new Error("HTTP " + res.status); return res.json(); })
          .then(function (doc) { return window.BT.decodeSeries(doc).bars; })
          .catch(function () { return null; });
      }
    }
    return assetSeriesCache[meta.file];
  }
  function resampleBars(bars, maxBars) {
    if (!bars || bars.length <= maxBars) return bars || [];
    var factor = Math.ceil(bars.length / maxBars);
    var out = [];
    for (var i = 0; i < bars.length; i += factor) {
      var slice = bars.slice(i, i + factor);
      var hi = -Infinity, lo = Infinity;
      slice.forEach(function (x) { if (x.h > hi) hi = x.h; if (x.l < lo) lo = x.l; });
      out.push({ t: slice[0].t, o: slice[0].o, h: hi, l: lo, c: slice[slice.length - 1].c });
    }
    return out;
  }
  function setAssetModes(canCandles) {
    var wrap = document.querySelector(".asset-modes");
    if (!wrap) return assetState.mode === "candles" && canCandles ? "candles" : "line";
    var lineBtn = wrap.querySelector('[data-asset-mode="line"]');
    var candleBtn = wrap.querySelector('[data-asset-mode="candles"]');
    if (candleBtn) candleBtn.classList.toggle("hidden", !canCandles);
    var mode = assetState.mode === "candles" && canCandles ? "candles" : "line";
    if (lineBtn) lineBtn.classList.toggle("active", mode === "line");
    if (candleBtn) candleBtn.classList.toggle("active", mode === "candles");
    return mode;
  }
  function collapseTvCard() {
    var card = $("tv-chart-card");
    if (!card) return;
    card.classList.remove("expanded");
    var btn = $("tv-expand");
    if (btn) {
      btn.textContent = "Expand";
      btn.setAttribute("aria-pressed", "false");
    }
  }
  function renderTradingView(b) {
    var box = $("tv-chart-widget");
    var meta = $("tv-chart-meta");
    if (!box) return;
    var CM = window.ChartMarks;
    if (!CM) {
      box.innerHTML = '<div class="chart-empty">Venue chart is unavailable: chart helper did not load.</div>';
      return;
    }
    var cfg = CM.widgetConfig(b);
    if (meta) meta.textContent = cfg.symbol + " \u00b7 " + cfg.intervalLabel + " \u00b7 data from TradingView";
    var key = String(b.id || "") + "|" + cfg.symbol + "|" + cfg.interval;
    if (tvWidgetKey === key && box.getAttribute("data-loaded") === "1") return;
    tvWidgetKey = key;
    box.setAttribute("data-loaded", "0");
    box.innerHTML = "";
    collapseTvCard();
    var container = document.createElement("div");
    container.className = "tradingview-widget-container";
    var widget = document.createElement("div");
    widget.className = "tradingview-widget-container__widget";
    var copyright = document.createElement("div");
    copyright.className = "tradingview-widget-copyright";
    copyright.innerHTML = '<a href="https://www.tradingview.com/symbols/' + encodeURIComponent(String(cfg.symbol || "").replace(":", "-")) +
      '/?utm_source=www.tradingview.com&utm_medium=widget_new&utm_campaign=advanced-chart" rel="noopener nofollow" target="_blank"><span class="blue-text">' +
      esc(cfg.symbol) + ' chart</span></a><span class="trademark"> by TradingView</span>';
    container.appendChild(widget);
    container.appendChild(copyright);
    box.appendChild(container);
    var script = document.createElement("script");
    script.type = "text/javascript";
    script.async = true;
    script.src = "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js";
    script.text = JSON.stringify({
      autosize: true,
      symbol: cfg.symbol,
      interval: cfg.interval,
      timezone: "Etc/UTC",
      theme: "dark",
      style: "1",
      locale: "en",
      withdateranges: true,
      hide_side_toolbar: false,
      allow_symbol_change: false,
      save_image: false,
      studies: [],
      show_popup_button: true,
      popup_width: "1000",
      popup_height: "650",
      support_host: "https://www.tradingview.com",
    });
    container.appendChild(script);
    box.setAttribute("data-loaded", "1");
  }
  function assetMarksFor(b, pair) {
    var CM = window.ChartMarks;
    if (!CM || !b) return [];
    return CM.buildMarks(b, pair);
  }
  function resetRulerMeasurement() {
    assetRuler.dragging = false;
    assetRuler.start = null;
    assetRuler.end = null;
    var ov = $("asset-ruler-overlay");
    if (ov) ov.innerHTML = "";
  }
  function rulerPointFromEvent(ev) {
    var box = $("asset-chart");
    if (!box || !assetPlot) return null;
    var rect = box.getBoundingClientRect();
    if (!rect || !rect.width || !rect.height) return null;
    var px = (ev.clientX - rect.left) / rect.width * assetPlot.W;
    var py = (ev.clientY - rect.top) / rect.height * assetPlot.H;
    px = Math.max(assetPlot.padL, Math.min(assetPlot.W - assetPlot.padR, px));
    py = Math.max(assetPlot.padT, Math.min(assetPlot.padT + assetPlot.plotH, py));
    var span = assetPlot.hi - assetPlot.lo;
    var price = assetPlot.lo + (1 - (py - assetPlot.padT) / assetPlot.plotH) * span;
    return { x: px, y: py, price: price };
  }
  function rulerReadout(start, end) {
    var ro = $("asset-ruler-readout");
    if (!ro) return;
    var CM = window.ChartMarks;
    var market = currentAssetBot ? currentAssetBot.market : "crypto";
    var stats = CM ? CM.rulerStats(start.price, end.price, assetPlot && assetPlot.atr) : null;
    if (!stats) { ro.textContent = "Ruler: price data unavailable."; return; }
    var sign = stats.delta >= 0 ? "+" : "-";
    var deltaText = sign + price(Math.abs(stats.delta), market);
    var pctText = (stats.pct >= 0 ? "+" : "-") + Math.abs(stats.pct).toFixed(2) + "%";
    var atrText = stats.atrMultiple == null ? "ATR n/a" : (stats.atrMultiple >= 0 ? "+" : "-") + stats.atrMultiple.toFixed(2) + " ATR(14)";
    ro.textContent = "A " + assetTagPrice(stats.start, market) + " \u2192 B " + assetTagPrice(stats.end, market) +
      " \u00b7 " + deltaText + " (" + pctText + ") \u00b7 " + atrText;
  }
  function drawRulerOverlay() {
    var ov = $("asset-ruler-overlay");
    if (!ov) return;
    if (!assetPlot || !assetRuler.start || !assetRuler.end) { ov.innerHTML = ""; return; }
    var a = assetRuler.start, b = assetRuler.end;
    var stats = window.ChartMarks ? window.ChartMarks.rulerStats(a.price, b.price, assetPlot.atr) : null;
    var col = stats && stats.delta < 0 ? RED : MINT;
    var midX = (a.x + b.x) / 2, midY = (a.y + b.y) / 2;
    var label = stats ? ((stats.delta >= 0 ? "+" : "-") + price(Math.abs(stats.delta), currentAssetBot ? currentAssetBot.market : "crypto") +
      " (" + (stats.pct >= 0 ? "+" : "-") + Math.abs(stats.pct).toFixed(2) + "%)") : "";
    var labW = Math.max(42, label.length * 5.6 + 8);
    var labX = Math.max(assetPlot.padL, Math.min(assetPlot.W - assetPlot.padR - labW, midX - labW / 2));
    var labY = Math.max(assetPlot.padT, Math.min(assetPlot.padT + assetPlot.plotH - 15, midY - 18));
    ov.innerHTML = '<svg viewBox="0 0 ' + assetPlot.W + ' ' + assetPlot.H + '" aria-hidden="true">' +
      '<line x1="' + a.x.toFixed(1) + '" y1="' + a.y.toFixed(1) + '" x2="' + b.x.toFixed(1) + '" y2="' + b.y.toFixed(1) + '" stroke="' + col + '" stroke-width="1.8" stroke-dasharray="5 3"/>' +
      '<circle cx="' + a.x.toFixed(1) + '" cy="' + a.y.toFixed(1) + '" r="4" fill="#000" stroke="' + col + '" stroke-width="2"/>' +
      '<circle cx="' + b.x.toFixed(1) + '" cy="' + b.y.toFixed(1) + '" r="4" fill="' + col + '" stroke="#000" stroke-width="1.5"/>' +
      (label ? '<rect x="' + labX.toFixed(1) + '" y="' + labY.toFixed(1) + '" width="' + labW.toFixed(1) + '" height="15" rx="4" fill="#191c21"/>' +
        '<text x="' + (labX + labW / 2).toFixed(1) + '" y="' + (labY + 10.5).toFixed(1) + '" fill="#e6edf3" font-size="9" font-weight="600" text-anchor="middle" font-family="system-ui, -apple-system, sans-serif">' + esc(label) + '</text>' : '') +
      '</svg>';
  }
  function drawAssetSvg(box, pts, opts) {
    if (!box) return false;
    assetPlot = null;
    if (!pts || pts.length < 2) {
      box.innerHTML = '<div class="chart-empty">' + esc(opts.empty || "No price history yet.") + "</div>";
      return false;
    }
    var W = 360, H = 208, padL = 6, padR = 62, padT = 16, padB = 14;
    var market = opts.market;
    var isCandles = opts.mode === "candles" && pts.every(function (p) {
      return isFinite(p.o) && isFinite(p.h) && isFinite(p.l) && isFinite(p.c);
    });
    var firstTs = pts[0].ts, lastTs = pts[pts.length - 1].ts;
    var allMarks = opts.showMarks === false ? [] : (opts.marks || []);
    var visibleMarks = allMarks.filter(function (m) {
      var priceOk = m && m.price != null && isFinite(Number(m.price));
      if (!priceOk) return false;
      if (m.type === "stop" || m.type === "target") {
        var endTs = m.endTs != null ? Number(m.endTs) : lastTs;
        return Number(m.ts) <= lastTs && endTs >= firstTs;
      }
      return Number(m.ts) >= firstTs && Number(m.ts) <= lastTs;
    });
    var lows = [], highs = [];
    pts.forEach(function (p) {
      var lo = isCandles ? p.l : (p.p != null ? p.p : p.c);
      var hi = isCandles ? p.h : (p.p != null ? p.p : p.c);
      lows.push(Number(lo)); highs.push(Number(hi));
    });
    visibleMarks.forEach(function (m) {
      if (m.type === "stop" || m.type === "target" || m.type === "entry" || m.type === "exit") {
        lows.push(Number(m.price)); highs.push(Number(m.price));
      }
    });
    var lo = Math.min.apply(null, lows), hi = Math.max.apply(null, highs);
    if (hi === lo) { var pad0 = Math.abs(hi) * 0.01 || 1; hi += pad0; lo -= pad0; }
    var vpad = (hi - lo) * 0.08; hi += vpad; lo -= vpad;
    var span = hi - lo, plotW = W - padL - padR, plotH = H - padT - padB;
    var x = function (ts) { return padL + plotW * ((ts - firstTs) / (lastTs - firstTs || 1)); };
    var y = function (v) { return padT + plotH * (1 - (v - lo) / span); };
    var gid = "ag" + String(opts.gid || "x").replace(/[^a-zA-Z0-9]/g, "");
    var svg = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(opts.aria || "Price chart") + '">' +
      '<rect x="0" y="0" width="' + W + '" height="' + H + '" fill="#000"/>' +
      '<defs><linearGradient id="' + gid + '" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0%" stop-color="' + MINT + '" stop-opacity="0.32"/>' +
      '<stop offset="68%" stop-color="' + MINT + '" stop-opacity="0.06"/>' +
      '<stop offset="100%" stop-color="#000000" stop-opacity="0"/>' +
      '</linearGradient>' +
      '<clipPath id="' + gid + 'clip"><rect x="' + padL + '" y="' + padT + '" width="' + plotW + '" height="' + plotH + '"/></clipPath></defs>';
    var levels = 4;
    for (var li = 0; li < levels; li++) {
      var lv = lo + (span * li) / (levels - 1);
      var ly = y(lv).toFixed(1);
      svg += '<line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + ly + '" y2="' + ly + '" stroke="#1c1f24" stroke-width="1" stroke-dasharray="1 4" stroke-linecap="round"/>' +
        '<text x="' + (W - padR + 7) + '" y="' + (Number(ly) + 3).toFixed(1) + '" fill="#6b7280" font-size="9.5" font-family="system-ui, -apple-system, sans-serif">' + esc(assetAxis(lv, market)) + "</text>";
    }
    if (isCandles) {
      var cw = Math.max(1, Math.min(7, (plotW / Math.max(pts.length, 1)) * 0.62));
      pts.forEach(function (p) {
        var cx = x(p.ts);
        var col = p.c >= p.o ? MINT : RED;
        svg += '<line x1="' + cx.toFixed(1) + '" x2="' + cx.toFixed(1) + '" y1="' + y(p.h).toFixed(1) + '" y2="' + y(p.l).toFixed(1) + '" stroke="' + col + '" stroke-width="1" opacity="0.82"/>';
        var top = y(Math.max(p.o, p.c)), bot = y(Math.min(p.o, p.c));
        var hgt = Math.max(1, bot - top);
        svg += '<rect x="' + (cx - cw / 2).toFixed(1) + '" y="' + top.toFixed(1) + '" width="' + cw.toFixed(1) + '" height="' + hgt.toFixed(1) + '" fill="' + col + '" rx="0.4"/>';
      });
    } else {
      var xy = pts.map(function (p) {
        var val = p.p != null ? p.p : p.c;
        return [x(p.ts), y(val)];
      });
      var line = xy.map(function (c, i) { return (i ? "L" : "M") + c[0].toFixed(1) + " " + c[1].toFixed(1); }).join(" ");
      var bottom = (padT + plotH).toFixed(1);
      var area = line + " L" + xy[xy.length - 1][0].toFixed(1) + " " + bottom + " L" + xy[0][0].toFixed(1) + " " + bottom + " Z";
      svg += '<path d="' + area + '" fill="url(#' + gid + ')"/>';
      svg += '<path d="' + line + '" fill="none" stroke="' + MINT + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>';
      var lx = xy[xy.length - 1][0], ly2 = xy[xy.length - 1][1];
      svg += '<circle cx="' + lx.toFixed(1) + '" cy="' + ly2.toFixed(1) + '" r="7" fill="' + MINT + '" opacity="0.18"/>' +
        '<circle cx="' + lx.toFixed(1) + '" cy="' + ly2.toFixed(1) + '" r="3.4" fill="' + MINT + '" stroke="#000" stroke-width="1.5"/>';
      var lastVal = pts[pts.length - 1].p != null ? pts[pts.length - 1].p : pts[pts.length - 1].c;
      var lab = assetTagPrice(lastVal, market);
      var labW = lab.length * 5.6 + 10;
      var labX = Math.max(padL, Math.min(W - padR - labW - 4, lx - labW - 8));
      var labY = Math.min(padT + plotH - 16, Math.max(2, ly2 - 22));
      svg += '<rect x="' + labX.toFixed(1) + '" y="' + labY.toFixed(1) + '" width="' + labW.toFixed(1) + '" height="15" rx="4" fill="#191c21"/>' +
        '<text x="' + (labX + labW / 2).toFixed(1) + '" y="' + (labY + 10.5).toFixed(1) + '" fill="#e6edf3" font-size="9.5" font-weight="600" text-anchor="middle" font-family="system-ui, -apple-system, sans-serif">' + esc(lab) + "</text>";
    }
    if (visibleMarks.length) {
      svg += '<g clip-path="url(#' + gid + 'clip)">';
      visibleMarks.sort(function (a, b) { return Number(a.ts) - Number(b.ts); });
      visibleMarks.forEach(function (m) {
        var col = m.type === "stop" ? "#e3b341" : m.type === "target" ? "#7aa2ff" :
          (m.type === "entry" ? (m.side === "short" ? RED : MINT) : (m.type === "exit" ? "#e6edf3" : (m.side === "short" ? RED : MINT)));
        if (m.type === "stop" || m.type === "target") {
          var lineStart = Math.max(Number(m.ts), firstTs);
          var lineEndTs = m.endTs != null ? Number(m.endTs) : lastTs;
          var lineEnd = Math.min(Math.max(lineEndTs, Number(m.ts)), lastTs);
          if (lineEnd < firstTs) return;
          var mx1 = x(lineStart), mx2 = x(lineEnd);
          if (mx2 <= mx1) mx2 = Math.min(W - padR, mx1 + 12);
          var my = y(Number(m.price));
          svg += '<line class="mark-line mark-' + m.type + '" x1="' + mx1.toFixed(1) + '" y1="' + my.toFixed(1) + '" x2="' + mx2.toFixed(1) + '" y2="' + my.toFixed(1) + '" stroke="' + col + '" stroke-width="1.4" stroke-dasharray="4 3"/>';
          if (mx2 - mx1 > 22) svg += '<text x="' + (mx2 - 3).toFixed(1) + '" y="' + (my - 3).toFixed(1) + '" text-anchor="end" fill="' + col + '" font-size="8.5" font-weight="700" font-family="system-ui, -apple-system, sans-serif">' + (m.type === "stop" ? "STOP" : "TP") + '</text>';
        } else {
          var mts = Number(m.ts);
          if (mts < firstTs || mts > lastTs) return;
          var cxM = x(mts), cyM = y(Number(m.price));
          var title = esc(m.label || m.type) + (m.price != null ? " " + esc(assetTagPrice(m.price, market)) : "");
          if (m.type === "entry") {
            if (m.side === "short") svg += '<polygon class="mark-entry mark-short" points="' + cxM.toFixed(1) + ',' + (cyM + 5).toFixed(1) + ' ' + (cxM - 4.5).toFixed(1) + ',' + (cyM - 3).toFixed(1) + ' ' + (cxM + 4.5).toFixed(1) + ',' + (cyM - 3).toFixed(1) + '" fill="' + col + '" stroke="#000" stroke-width="1"><title>' + title + '</title></polygon>';
            else svg += '<polygon class="mark-entry mark-long" points="' + cxM.toFixed(1) + ',' + (cyM - 5).toFixed(1) + ' ' + (cxM - 4.5).toFixed(1) + ',' + (cyM + 3).toFixed(1) + ' ' + (cxM + 4.5).toFixed(1) + ',' + (cyM + 3).toFixed(1) + '" fill="' + col + '" stroke="#000" stroke-width="1"><title>' + title + '</title></polygon>';
          } else if (m.type === "exit") {
            svg += '<circle class="mark-exit" cx="' + cxM.toFixed(1) + '" cy="' + cyM.toFixed(1) + '" r="3.8" fill="' + col + '" stroke="#000" stroke-width="1.2"><title>' + title + '</title></circle>';
          } else {
            svg += '<circle class="mark-dot" cx="' + cxM.toFixed(1) + '" cy="' + cyM.toFixed(1) + '" r="1.5" fill="' + col + '" opacity="0.65"/>';
          }
        }
      });
      svg += '</g>';
    }
    svg += "</svg>";
    box.innerHTML = svg;
    assetPlot = { W: W, H: H, padL: padL, padR: padR, padT: padT, padB: padB, plotW: plotW, plotH: plotH,
      firstTs: firstTs, lastTs: lastTs, lo: lo, hi: hi, market: market, atr: opts.atr, isCandles: isCandles };
    if (opts.goalStart) opts.goalStart.textContent = shortTs(firstTs);
    if (opts.goalMid) opts.goalMid.textContent = shortTs(pts[Math.floor((pts.length - 1) / 2)].ts);
    if (opts.goalEnd) {
      var ageSec = Date.now() / 1000 - lastTs;
      opts.goalEnd.textContent = (opts.liveEnd && ageSec <= STALE_MINUTES * 60) ? "now" : shortTs(lastTs);
    }
    return true;
  }
  function renderAsset(b, d) {
    currentAssetBot = b; currentAssetData = d;
    var pair = (b.symbols || [])[0] || "\u2014";
    var key = assetKey(b);
    if (assetState.key !== key) { assetState.key = key; assetState.range = null; assetState.mode = "line"; resetRulerMeasurement(); }
    var marks = assetMarksFor(b, pair);
    if ($("bot-pair")) $("bot-pair").textContent = pair;
    if ($("bot-icon")) { $("bot-icon").textContent = mktGlyph(b.market); $("bot-icon").className = "mkt-icon " + String(b.market || ""); }
    var live = livePricePoints(b, pair);
    var current = currentAssetPrice(b, pair, live);
    if ($("asset-price")) $("asset-price").textContent = current == null ? "\u2014" : price(current, b.market);
    var chg = priceChangeInfo(live);
    var cp = $("asset-change"), cl = $("asset-change-label");
    if (cp) {
      if (chg.pct == null) { cp.className = "change-pill flat"; cp.textContent = "\u2014"; }
      else {
        var arrow = chg.pct > 0 ? "\u2191 " : chg.pct < 0 ? "\u2193 " : "";
        cp.className = "change-pill " + tone(chg.pct);
        cp.textContent = arrow + pct(chg.pct);
      }
    }
    if (cl) cl.textContent = chg.label;
    if ($("asset-market-icon")) { $("asset-market-icon").textContent = mktGlyph(b.market); $("asset-market-icon").className = "mkt-icon " + String(b.market || ""); }
    if ($("asset-market-pair")) $("asset-market-pair").textContent = pair;
    if ($("asset-market-bot")) $("asset-market-bot").textContent = b.name;
    var stateEl = $("asset-market-status");
    if (stateEl) {
      stateEl.textContent = botStateLabel(b);
      stateEl.className = "estate " + (b.stopped ? "stop" : (!b.enabled ? "off" : (b.paused ? "pause" : "on")));
    }
    var lc = b.last_check;
    var checkEl = $("asset-market-check");
    if (checkEl) {
      if (lc && lc.ts) {
        var stale = (Date.now() / 1000 - lc.ts) > STALE_MINUTES * 60;
        checkEl.textContent = "Last checked " + ago(lc.ts) + (stale ? " (not recent)" : "");
        checkEl.className = stale ? "stale-check" : "";
      } else { checkEl.textContent = "Last checked never"; checkEl.className = "stale-check"; }
    }
    if ($("asset-marks-empty")) {
      $("asset-marks-empty").textContent = marks.length ? "" :
        ("No recorded trades for " + pair + " yet. No marks are drawn.");
    }
    renderTradingView(b);
    if (!assetState.range) assetState.range = live.length >= 2 ? "Live" : "1D";
    document.querySelectorAll(".asset-ranges .range-chip").forEach(function (btn) {
      btn.classList.toggle("active", btn.getAttribute("data-range") === assetState.range);
    });
    var seq = ++assetRenderSeq;
    var box = $("asset-chart"), note = $("asset-chart-note"), source = $("asset-source-note");
    var startEl = $("asset-chart-start"), midEl = $("asset-chart-mid"), endEl = $("asset-chart-end");
    if (assetState.range === "Live") {
      setAssetModes(false);
      var liveAtr = null;
      (b.market_checks || []).forEach(function (m) {
        if (m.pair === pair && m.atr != null && isFinite(Number(m.atr))) liveAtr = Number(m.atr);
      });
      var okLive = drawAssetSvg(box, live, { mode: "line", market: b.market, gid: key + "live", aria: "Live price", liveEnd: true,
        marks: marks, showMarks: assetState.showMarks !== false, atr: liveAtr,
        goalStart: startEl, goalMid: midEl, goalEnd: endEl,
        empty: "Live price history starts on the next check. Use 1D, 1W, 1M or 1Y for recorded market history." });
      if (note) note.textContent = live.length >= 2 ? "Tick prices recorded by this bot (one per check)." : "No live tick prices recorded yet.";
      if (source) source.textContent = live.length >= 2 ? "Live ticks" : "";
      if (!okLive) { if (startEl) startEl.textContent = "\u2014"; if (midEl) midEl.textContent = ""; if (endEl) endEl.textContent = "\u2014"; }
      return;
    }
    if (source) source.textContent = "Recorded market history";
    if (note) note.textContent = "Loading recorded price history...";
    loadAssetIndex().then(function (index) {
      if (seq !== assetRenderSeq) return null;
      var meta = index ? chooseAssetSeries(index, b) : null;
      if (!meta) {
        setAssetModes(false);
        drawAssetSvg(box, [], { empty: "No recorded price history is available for " + pair + " yet." });
        if (note) note.textContent = "No recorded price history for this asset.";
        if (source) source.textContent = "";
        if (startEl) startEl.textContent = "\u2014"; if (midEl) midEl.textContent = ""; if (endEl) endEl.textContent = "\u2014";
        return null;
      }
      return loadAssetBars(meta).then(function (bars) {
        if (seq !== assetRenderSeq) return;
        if (!bars || !bars.length) {
          setAssetModes(false);
          drawAssetSvg(box, [], { empty: "Could not load recorded price bars for " + pair + "." });
          if (note) note.textContent = "Recorded price bars are not available.";
          if (startEl) startEl.textContent = "\u2014"; if (midEl) midEl.textContent = ""; if (endEl) endEl.textContent = "\u2014";
          return;
        }
        var cut = bars[bars.length - 1].t - ASSET_RANGE_SECONDS[assetState.range];
        var vis = bars.filter(function (x) { return x.t >= cut; });
        if (vis.length < 2) vis = bars.slice(-2);
        var canCandles = vis.every(function (x) {
          return isFinite(x.o) && isFinite(x.h) && isFinite(x.l) && isFinite(x.c);
        });
        var mode = setAssetModes(canCandles);
        var useBars = mode === "candles" && canCandles;
        var shown = resampleBars(vis, useBars ? 170 : 320);
        var pts = shown.map(function (x) {
          return { ts: x.t, o: x.o, h: x.h, l: x.l, c: x.c, p: x.c };
        });
        var atr = (window.ChartMarks && window.ChartMarks.computeAtr) ? window.ChartMarks.computeAtr(vis, 14) : null;
        var ok = drawAssetSvg(box, pts, { mode: useBars ? "candles" : "line", market: b.market,
          gid: key + assetState.range, aria: pair + " price", liveEnd: false,
          marks: marks, showMarks: assetState.showMarks !== false, atr: atr,
          goalStart: startEl, goalMid: midEl, goalEnd: endEl,
          empty: "Not enough recorded bars for " + assetState.range + "." });
        if (!ok) {
          if (startEl) startEl.textContent = "\u2014"; if (midEl) midEl.textContent = ""; if (endEl) endEl.textContent = "\u2014";
        }
        if (note) {
          note.textContent = (meta.tf || "") + " bars with OHLC from " + (meta.venue || "recorded market data") +
            ". Latest bar " + shortTime(meta.end_utc) + "." +
            (canCandles ? (useBars ? " Candles use these real OHLC bars." : " Line uses the real close of each bar.") : " Line only: no OHLC bars for this series.");
        }
        if (source) source.textContent = "Real " + (meta.tf || "") + " bars";
      });
    }).catch(function () {
      if (seq === assetRenderSeq) { if (note) note.textContent = "Could not load recorded price history."; }
    });
  }
  function redrawAsset() {
    if (lastData && currentAssetBot) renderAsset(currentAssetBot, lastData);
  }

  function renderBrain(b) {
    var box = $("bot-brain-body");
    var modeEl = $("bot-brain-mode");
    if (!box) return;
    var br = b.brain || {};
    var mode = String(br.mode || "shadow").toUpperCase();
    if (modeEl) {
      modeEl.textContent = mode + (br.shadow_only ? " \u00b7 read-only" : "");
      modeEl.className = "tag " + (mode === "ON" ? "buy" : mode === "OFF" ? "end" : "info");
    }
    var g = br.guard || {};
    var tm = br.trade_manager || {};
    var allowed = br.allowed_manager_rules || [];
    var fp = function (v) { var n = Number(v); return isFinite(n) ? (n * 100).toFixed(2) + "%" : "\u2014"; };
    var tmText = allowed.length
      ? "ON: " + allowed.map(function (k) { return k === "break_even_after_r" ? "break-even after +" + Number(tm.break_even_after_r) + "R" : k; }).join(", ") + ". All other managed exits are OFF."
      : "All managed exits are OFF: no managed exit has Gate V2 evidence for this bot's rule and timeframe.";
    var html = '<div class="kv"><span>Mode</span><b>' + esc(mode) + (br.shadow_only ? " (shadow: writes decisions only, changes nothing)" : "") + "</b></div>" +
      '<p class="reason"><b>Guard:</b> pause new entries at daily loss ' + fp(g.daily_loss_pct) +
      " \u00b7 losing streak " + esc(g.losing_streak) + " losses \u00b7 drawdown from equity high " + fp(g.drawdown_pct) +
      " (resume at " + fp(g.resume_drawdown_pct) + " or less) \u00b7 allowed hours " + esc(g.allowed_hours_utc) + " UTC.</p>" +
      '<p class="reason"><b>Trade manager:</b> ' + esc(tmText) + "</p>";
    var decs = br.decisions || [];
    html += '<div class="brain-decisions">' + (decs.length ? decs.map(function (x) {
      var inp = x.inputs || {};
      var bits = [];
      Object.keys(inp).slice(0, 6).forEach(function (k) {
        var v = inp[k];
        if (v == null || typeof v === "object") return;
        bits.push(k + "=" + (typeof v === "number" ? Number(v).toFixed(Math.abs(v) < 10 && Math.abs(v) > 0 ? 4 : 2) : String(v)));
      });
      return '<div class="log-entry"><div class="meta">' +
        esc(String(x.time || "").replace("T", " ").replace("Z", " UTC")) + " \u00b7 " +
        '<span class="tag info">' + esc(x.rule || "RULE") + "</span> \u00b7 " +
        '<span class="brain-do">' + esc(x.would_do || "") + "</span></div>" +
        '<div class="txt">' + esc(x.reason || "") + (bits.length ? '<br><span class="muted">' + esc(bits.join(" \u00b7 ")) + "</span>" : "") + "</div></div>";
    }).join("") : '<div class="brain-empty">No shadow decisions yet. The brain checks guard limits and open trades on each tick and writes would-do decisions to the bot brain log.</div>') + "</div>";
    box.innerHTML = html;
  }

  function renderBot(d, bid) {
    var b = (d.bots || []).filter(function (x) { return x.id === bid; })[0];
    if (!b) {
      $("bot-name").textContent = "Bot not found";
      $("bot-equity").textContent = "\u2014";
      return;
    }
    document.title = b.name + " \u00b7 " + signedUsd(b.pnl);
    statusBlock("bot-", d, b);
    populateEditForm(b);
    renderAutoTune(b);
    var saveBtn = $("bot-save-settings");
    if (saveBtn && !tuningEdit) { saveBtn.disabled = false; saveBtn.textContent = "Save changes"; }
    var iconEl = $("bot-icon");
    if (iconEl) { iconEl.textContent = mktGlyph(b.market); iconEl.className = "mkt-icon " + String(b.market || ""); }
    $("bot-name").textContent = b.name;
    $("bot-symbols").textContent = marketName(b.market) + " \u00b7 " + (b.symbols || []).join(", ");
    if ($("bot-leverage-pill")) $("bot-leverage-pill").textContent = Number(b.leverage || 1) + "x";
    if ($("bot-size-pill")) $("bot-size-pill").textContent = sizePillText(b);
    if ($("bot-tf-pill")) $("bot-tf-pill").textContent = tfShort(b.timeframe);
    var statePill = $("bot-state-pill");
    if (statePill) {
      statePill.textContent = botStateLabel(b);
      statePill.className = "estate " + (b.stopped ? "stop" : (!b.enabled ? "off" : (b.paused ? "pause" : "on")));
    }
    bigMoney($("bot-equity"), b.equity);
    setPill($("bot-pnl"), b.pnl, b.pnl_pct);
    setPill($("bot-today"), b.today_pnl, b.today_pnl_pct);
    $("bot-cash").textContent = usd(b.cash);
    $("bot-fees").textContent = usd(b.fees_paid);
    $("bot-start").textContent = usd(b.starting_balance, 0);
    $("bot-dd").textContent = "-" + Number(b.max_drawdown_pct || 0).toFixed(2) + "%";
    if ($("bot-money-left")) $("bot-money-left").textContent = usd(b.equity);
    if ($("bot-loss-cap")) $("bot-loss-cap").textContent = capText(b) + (b.loss_cap_usd != null && !b.stopped ? " (room " + usd(b.loss_cap_remaining_usd) + ")" : "");
    if ($("bot-time-left")) $("bot-time-left").textContent = timeLeftText(b) + (b.duration_days != null && b.run_ends_at && !b.stopped ? " \u00b7 ends " + shortTime(b.run_ends_at) : "");
    var stoppedBanner = $("bot-stopped");
    if (stoppedBanner) {
      if (b.kill_triggered) {
        stoppedBanner.className = "banner";
        stoppedBanner.innerHTML = esc(b.kill_reason || "Kill floor reached") + '<span class="banner-sub">The run is stopped and marked dead. Restart from Manage after an owner reset.</span>';
      } else if (b.stopped) {
        stoppedBanner.className = "banner";
        stoppedBanner.innerHTML = esc(b.stop_reason || "Stopped") + '<span class="banner-sub">Keeps its record. Use Restart in Manage for a fresh loss cap and duration.</span>';
      } else { stoppedBanner.className = "banner hidden"; stoppedBanner.textContent = ""; }
    }
    var stoppedReason = $("bot-stopped-reason");
    if (stoppedReason) stoppedReason.textContent = b.stopped && b.stop_reason ? b.stop_reason : "";
    var feeModelEl = $("bot-fee-model");
    if (feeModelEl) feeModelEl.textContent = feeSourceLine(b);
    var s = tradeSource(b);
    $("bot-ntrades").textContent = s.closed_trades == null ? "\u2014" : s.closed_trades + (s.win_rate_pct == null ? "" : " \u00b7 " + Math.round(s.win_rate_pct) + "% win") + " \u00b7 win rate " + winRateInfo(s).text;
    if ($("bot-waiting")) $("bot-waiting").textContent = waitingInfo(b);
    var st = b.settings || {};
    $("bot-tpd").textContent = b.trades_per_day == null ? "\u2014" : Number(b.trades_per_day).toFixed(2);
    $("bot-tf").textContent = st.timeframe || b.timeframe || "\u2014";
    $("bot-rt").textContent = st.round_trip_cost_pct == null ? "\u2014" : Number(st.round_trip_cost_pct).toFixed(2) + "%";
    $("bot-lev").textContent = Number(b.leverage || 1) + "x (max " + Number(b.leverage_max || 5) + "x)";
    $("bot-mode").textContent = b.maker_entry
      ? "Yes: limit at the signal price, " + Number(st.maker_fee_pct == null ? 0.10 : st.maker_fee_pct).toFixed(2) + "% fee"
      : "No: taker " + Number(st.taker_fee_pct == null ? 0.10 : st.taker_fee_pct).toFixed(2) + "% fee";
    $("bot-funding").textContent = usd(b.funding_paid);
    $("bot-funding-note").textContent = b.funding_note || "";
    var levWarn = $("bot-lev-warn");
    if (levWarn) {
      if (b.leverage_warning) { levWarn.className = "banner warn"; levWarn.textContent = b.leverage_warning; }
      else { levWarn.className = "banner warn hidden"; levWarn.textContent = ""; }
    }
    var feeWarn = $("bot-fee-warn");
    if (feeWarn) {
      if (b.fee_warning) { feeWarn.className = "banner warn"; feeWarn.innerHTML = '<details><summary>Fee warning</summary><span class="banner-sub">' + esc(b.fee_warning) + "</span></details>"; }
      else { feeWarn.className = "banner warn hidden"; feeWarn.textContent = ""; }
    }
    var dayMode = b.strategy === "daytrade";
    var volMode = b.strategy === "volume-breakout";
    var stratDef = strategyForBot(b);
    var stratName = stratDef ? stratDef.name : (b.strategy || "trend");
    $("bot-rules").innerHTML = "<b>Strategy:</b> " + esc(stratName) + " (" + esc(stratDef ? stratDef.status : "not loaded") + "). <b>Rules:</b> " + esc(b.profile_label) + ". Risk per trade: " + esc(b.risk_note || "") +
      (volMode
        ? ". Long only on closed daily candles: close above the prior " + esc(st.breakout) + "-day high and volume above " + esc(st.volume_factor) + " x its " + esc(st.volume_lookback) + "-day average. Exit on a close below the " + esc(st.exit_ma) + "-day average (fills at the next daily open) or on the " + esc(st.stop) + ". 1% risk, 1x leverage, one position per coin. "
        : ". Size = risk amount / stop distance; stop distance = 1.5 x ATR(14) of the signal timeframe or the swing beyond the entry, whichever is further; the size is cut to the bot's leverage ceiling (" + Number(b.leverage_max || 5) + "x) and the " + Number(b.liq_gap || 1.6) + "x liquidation gap. ") +
      (dayMode ? "Exit when the 4h trend filter flips or the stop is hit. Entry rule: " + esc(b.day_entry || "current") +
        ". This is a DAY TRADING bot: it can go LONG or SHORT (shorts are labelled). " +
        "Leverage " + Number(b.leverage || 1) + "x (ceiling " + Number(b.leverage_max || 5) + "x). "
        : (b.short_allowed || b.allow_shorts || st.allow_shorts
          ? "Hard stop " + esc(st.stop) + ", exit when a candle closes below the " + esc(st.exit_ma) +
            "-bar average for a long, or above it for a short. This bot can go LONG or SHORT (shorts are labelled). " +
            "The short rule mirrors the long rule: close below the " + esc(st.ma_period) + "-bar average, a fresh " + esc(st.breakout) +
            "-bar lower low, and the average falling over " + esc(st.slope_lb) + " bars. Shorts pay a paper borrow cost of " +
            (st.short_borrow_rate_daily_pct != null ? Number(st.short_borrow_rate_daily_pct).toFixed(2) : "0.03") +
            "% of the short notional per day (about " + ((st.short_borrow_rate_daily_pct != null ? Number(st.short_borrow_rate_daily_pct) : 0.03) * 365).toFixed(2) + "% a year; assumption, not a real borrow rate) while open. " +
            "Leverage " + Number(b.leverage || 1) + "x (ceiling " + Number(b.leverage_max || 5) + "x). "
          : "Hard stop " + esc(st.stop) + ", exit when a candle closes below the " + esc(st.exit_ma) +
            "-bar average. This bot is long only. Leverage " + Number(b.leverage || 1) + "x (ceiling " + Number(b.leverage_max || 5) + "x). ")) +
      (st.daily_only ? "Daily candles only: acts on a new trading day." :
        "Checked every 5 minutes on closed " + esc(tfName(st.timeframe)) + " candles; an entry is checked once per closed candle.") +
      " Entry: " + esc(b.entry_mode_label || (b.maker_entry ? "maker entry" : "taker entry")) +
      ". Round trip cost (fee plus slippage): " + (st.round_trip_cost_pct == null ? "\u2014" : Number(st.round_trip_cost_pct).toFixed(3) + "%") +
      ". Fee model: " + esc(feeSourceLine(b)) + " Data source: " + esc(b.data_source) + ".";
    var noteEl = $("bot-note");
    if (noteEl) { noteEl.textContent = b.note || ""; }
    renderScorecard(b);
    renderBrain(b);
    renderCalculator(b);
    renderPoolSlice(b);
    renderManual(b);
    renderBrackets(b);
    renderCalcCheck(b);
    renderBotBacktest(b);
    chart($("bot-chart"), $("bot-chart-start"), $("bot-chart-end"), b.curve, b.starting_balance, "bot");
    renderAsset(b, d);

    var pending = (b.pending_orders || []).map(function (o) {
      if (o.order_type === "next_open_entry" || o.order_type === "next_open_exit") {
        var isExit = o.order_type === "next_open_exit";
        var sideWord = o.side === "short" ? "SHORT" : "LONG";
        return '<article class="pos"><div class="pos-head"><span class="pos-pair">' + esc(o.pair) +
          ' <span class="tag info">' + (isExit ? "EXIT PENDING" : "NEXT OPEN PENDING") + '</span></span></div>' +
          '<div class="kv"><span>Pending order</span><b>' + (isExit ? "Close " : (o.side === "short" ? "SELL SHORT " : "BUY ")) + sideWord + "</b></div>" +
          (o.stop != null && !isExit ? '<div class="kv"><span>Hard stop if filled</span><b>' + price(o.stop, b.market) + "</b></div>" : "") +
          '<div class="kv"><span>Fill rule</span><b>fills at next open</b></div>' +
          '<p class="reason">Recorded in the state file: fills at next open (the first ' + esc(b.timeframe || "") +
          ' candle open after the signal candle ' + esc(shortTime(o.signal_time || o.placed_at)) +
          "), with normal fee and slippage. It never fills on the signal candle and is filled only once. " +
          esc(o.reason || "") + "</p></article>";
      }
      return '<article class="pos"><div class="pos-head"><span class="pos-pair">' + esc(o.pair) + ' <span class="tag info">LIMIT WAITING</span></span></div>' +
        '<div class="kv"><span>Maker limit order</span><b>' + (o.side === "short" ? "SELL SHORT at " : "BUY at ") + price(o.limit, b.market) + "</b></div>" +
        '<div class="kv"><span>Hard stop if filled</span><b>' + price(o.stop, b.market) + "</b></div>" +
        '<p class="reason">Fills only if a later candle trades through the limit within ' + esc(o.expires_candles) +
        " candles (maker fee " + Number(st.maker_fee_pct == null ? 0.10 : st.maker_fee_pct).toFixed(2) + "%, no entry slippage); otherwise it is cancelled. Placed " + esc(shortTime(o.placed_at)) + ".</p></article>";
    }).join("");
    $("bot-positions").innerHTML = pending + ((b.open_positions || []).length ? b.open_positions.map(function (p) {
      if (p.manual) return manualPositionCard(p, b);
      var isShort = p.side === "short";
      var liqRows = "";
      if (p.liquidation_price) {
        liqRows = '<div class="kv stop"><span>Liquidation price (paper est.)</span><b>' + price(p.liquidation_price, b.market) + "</b></div>" +
          '<div class="kv dist"><span>Distance to liquidation</span><b>' + Number(p.distance_to_liquidation_pct).toFixed(2) + "%</b></div>";
      }
      var pStopMove = Math.abs(Number(p.entry_price || 0) - Number(p.stop_price || 0));
      var pRiskAmount = p.risk_amount != null ? Number(p.risk_amount) : Number(p.qty || 0) * pStopMove + Number(p.round_trip_fee || 0);
      var pRiskPct = p.risk_pct != null ? Number(p.risk_pct) : (b.equity ? pRiskAmount / Number(b.equity) * 100 : 0);
      var pCalc = { pair: p.pair, qty: p.qty, stop_distance: pStopMove,
        stop_distance_pct: p.stop_distance_pct == null ? (Number(p.entry_price) ? pStopMove / Number(p.entry_price) * 100 : null) : p.stop_distance_pct,
        risk_amount: pRiskAmount, risk_pct: pRiskPct, risk_planned: p.risk_planned, risk_mode: p.risk_mode,
        risk_setting: p.risk_setting, leverage_used: p.leverage, notional: p.notional, round_trip_fee: p.round_trip_fee };
      var pCap = cappedLeverageNote(pCalc);
      return '<article class="pos">' +
        '<div class="pos-head"><span class="pos-pair">' + esc(p.pair) + (isShort ? ' <span class="tag sell">SHORT</span>' : "") + '</span>' +
        '<span class="pos-pnl ' + tone(p.unrealized_pnl) + '">' + signedUsd(p.unrealized_pnl) + " (" + pct(p.unrealized_pnl_pct) + ")</span></div>" +
        '<div class="calc-worst"><span class="calc-worst-label">Worst case if the stop is hit</span><b>' + stopLossSentence(pCalc, b.equity) + '</b></div>' +
        '<p class="calc-build">' + esc(stopBuildSentence(pCalc, b.market)) + '</p>' +
        '<p class="calc-detail">' + esc(stopMoveDetail(pCalc, b.market)) + '</p>' +
        (pCap ? '<p class="calc-cap-note">' + esc(pCap) + '</p>' : "") +
        '<div class="kv"><span>Leverage</span><b>' + Number(p.leverage || 1) + "x</b></div>" +
        '<div class="kv"><span>Position size</span><b>' + usd(p.notional) + "</b></div>" +
        '<div class="kv"><span>Margin used</span><b>' + usd(p.margin_used) + "</b></div>" +
        liqRows +
        '<div class="kv"><span>Funding cost so far (paper est.)</span><b>' + usd(p.funding_cost) + " at " + Number(p.funding_rate_annual_pct || 8).toFixed(0) + "% a year on the borrowed part</b></div>" +
        (isShort && p.borrow_rate_daily_pct ? '<div class="kv"><span>Borrow cost so far (paper assumption)</span><b>' + usd(p.borrow_cost) + " at " + Number(p.borrow_rate_daily_pct).toFixed(2) + "% of the short notional per day (about " + (Number(p.borrow_rate_daily_pct) * 365).toFixed(2) + "% a year). Not a real borrow rate.</b></div>" : "") +
        '<div class="kv"><span>Entry mode</span><b>' + (p.fee_mode === "maker"
          ? "maker entry (" + Number(st.maker_fee_pct == null ? 0.10 : st.maker_fee_pct).toFixed(2) + "%)"
          : "taker entry (" + Number(st.taker_fee_pct == null ? 0.10 : st.taker_fee_pct).toFixed(2) + "%)") + "</b></div>" +
        (p.stop_price != null ? '<div class="kv"><span>Current stop</span><b>' + price(p.stop_price, b.market) + "</b></div>" : "") +
        (p.exit_plan_lines && p.exit_plan_lines.length
          ? '<div class="kv exit-plan"><span>Exit plan</span><b>' + p.exit_plan_lines.map(function (line) { return esc(line); }).join("<br>") + "</b></div>" +
            (p.exit_level != null ? '<div class="kv"><span>Watching exit level</span><b>' + price(p.exit_level, b.market) + " on closed " + esc(b.timeframe) + " candles</b></div>" : "")
          : (p.exit_rule ? '<div class="kv exit-plan"><span>Exit plan</span><b>' + esc(p.exit_rule) + "<br>" + esc(p.stop_line) + (p.trailing_line ? "<br>" + esc(p.trailing_line) : "") + "</b></div>" : "")) +
        '<div class="kv stop"><span>Hard stop</span><b>' + price(p.stop_price, b.market) + "</b></div>" +
        '<div class="kv dist"><span>Distance from last price to stop</span><b>' + Number(p.distance_to_stop_pct).toFixed(2) + "%</b></div>" +
        '<div class="kv"><span>Last price</span><b>' + price(p.last_price, b.market) + "</b></div>" +
        '<div class="kv"><span>' + (isShort ? "Sold short at" : "Bought at") + '</span><b>' + price(p.entry_price, b.market) + "</b></div>" +
        '<div class="kv"><span>Amount</span><b>' + qty(p.qty) + " (" + usd(p.notional) + ")</b></div>" +
        '<div class="kv"><span>Opened</span><b>' + shortTime(p.entry_time) + "</b></div>" +
        '<p class="reason"><b>Why ' + (isShort ? "shorted" : "bought") + ':</b> ' + esc(p.entry_reason) + "</p></article>";
    }).join("") : '<div class="empty">No open position. The bot is waiting for a signal that meets all its rules.</div>');

    var mk = b.market_checks || [];
    $("bot-market").innerHTML = mk.length ? mk.map(function (m) {
      var chip = function (label, on) { return '<span class="chip ' + (on ? "yes" : "no") + '">' + (on ? "\u2713 " : "\u2717 ") + esc(label) + "</span>"; };
      if (b.strategy === "volume-breakout") {
        return '<div class="mkt-pair"><div class="mkt-head"><span>' + esc(m.pair) + '</span><span>' + price(m.price, b.market) + "</span></div>" +
          '<div class="chips">' + chip("Volume above " + esc(st.volume_factor) + "x " + esc(st.volume_lookback) + "-day avg", m.volume_ok) + chip("Close above " + esc(st.breakout) + "-day high", m.breakout_ok) + "</div>" +
          '<div class="mkt-note">Close ' + price(m.close, b.market) + " \u00b7 prior " + esc(st.breakout) + "-day high " + price(m.prior_high, b.market) +
          " \u00b7 volume " + (m.volume == null ? "n/a" : Number(m.volume).toLocaleString()) + " vs avg " + (m.volume_avg == null ? "n/a" : Number(m.volume_avg).toLocaleString()) +
          " \u00b7 " + esc(st.exit_ma) + "-day avg " + price(m.ma, b.market) + " \u00b7 ATR " + price(m.atr, b.market) +
          (m.candle_time ? " \u00b7 candle " + esc(m.candle_time) : "") + "</div></div>";
      }
      if (b.strategy === "daytrade") {
        var trend = m.trend_4h || "flat";
        return '<div class="mkt-pair"><div class="mkt-head"><span>' + esc(m.pair) + '</span><span>' + price(m.price, b.market) + "</span></div>" +
          '<div class="chips">' + chip("4h trend: " + trend, trend !== "flat") + chip("15m long trigger", m.fresh_high) + "</div>" +
          '<div class="mkt-note">' + esc(m.filter_reason || "") + " Close " + price(m.close, b.market) +
          " \u00b7 4h avg " + price(m.ma, b.market) + " \u00b7 20-bar high " + price(m.prior_high, b.market) +
          " \u00b7 20-bar low " + price(m.prior_low, b.market) + " \u00b7 ATR " + price(m.atr, b.market) +
          (m.candle_time ? " \u00b7 candle " + esc(m.candle_time) : "") + "</div></div>";
      }
      var trendShort = (b.short_allowed || b.allow_shorts || st.allow_shorts) && b.strategy !== "orb";
      return '<div class="mkt-pair"><div class="mkt-head"><span>' + esc(m.pair) + '</span><span>' + price(m.price, b.market) + "</span></div>" +
        '<div class="chips">' + chip("Above " + st.ma_period + "-bar avg", m.above_ma) + chip("Fresh " + st.breakout + "-bar high", m.fresh_high) + chip(st.ma_period + "-bar avg rising", m.ma_rising) +
        (trendShort ? chip("Below " + st.ma_period + "-bar avg", m.below_ma) + chip("Fresh " + st.breakout + "-bar low", m.fresh_low) + chip(st.ma_period + "-bar avg falling", m.ma_falling) : "") + "</div>" +
        '<div class="mkt-note">Close ' + price(m.close, b.market) + " \u00b7 " + esc(st.ma_period) + "-bar avg " + price(m.ma, b.market) +
        " \u00b7 last " + esc(st.breakout) + "-bar high " + price(m.prior_high, b.market) +
        (trendShort ? " \u00b7 last " + esc(st.breakout) + "-bar low " + price(m.prior_low, b.market) : "") + " \u00b7 ATR " + price(m.atr, b.market) +
        (m.candle_time ? " \u00b7 candle " + esc(m.candle_time) : "") + "</div>" +
        (trendShort && (m.long_reason || m.short_reason) ? '<div class="mkt-note">' + esc(m.long_reason || "") + " " + esc(m.short_reason || "") + "</div>" : "") + "</div>";
    }).join("") : '<div class="muted">No market check yet.</div>';

    var tagText = { stop: "Stop loss", stop_gap: "Stop gap", trend_break: "Trend break", volume_exit: "Volume exit", end_of_data: "End of data",
                    liquidation: "Liquidation", filter_flip: "4h flip", config_change: "Setting change", manual: "Manual" };
    var tagClass = { stop: "stop", stop_gap: "stop", trend_break: "trend", volume_exit: "trend", end_of_data: "end",
                     liquidation: "stop", filter_flip: "trend", config_change: "trend", manual: "manual" };
    $("bot-trades").innerHTML = (b.recent_trades || []).length ? b.recent_trades.map(function (t) {
      var cls = t.pnl > 0 ? "win" : t.pnl < 0 ? "loss" : "";
      return '<article class="trade ' + cls + '">' +
        '<div class="trade-head"><span class="trade-pair">' + esc(t.pair) +
        (t.side === "short" ? ' <span class="tag sell">SHORT</span>' : "") + "<small>" + qty(t.qty) +
        (Number(t.leverage || 1) > 1 ? " \u00b7 " + Number(t.leverage) + "x" : "") + "</small></span>" +
        '<span class="trade-pnl ' + tone(t.pnl) + '">' + signedUsd(t.pnl) + " (" + pct(t.pnl_pct) + ")</span></div>" +
        '<div class="trade-line">' + (t.side === "short" ? "Shorted " : "Bought ") + price(t.entry_price, b.market) +
        (t.side === "short" ? " \u2192 covered " : " \u2192 sold ") + price(t.exit_price, b.market) +
        '<span class="tag ' + (tagClass[t.exit_kind] || "end") + '">' + esc(tagText[t.exit_kind] || t.exit_kind) + "</span></div>" +
        '<div class="trade-line muted">' + shortTime(t.entry_time) + " \u2192 " + shortTime(t.exit_time) + " \u00b7 fees " + usd(t.fees) +
        (t.funding ? " \u00b7 funding " + usd(t.funding) : "") + (t.borrow ? " \u00b7 borrow " + usd(t.borrow) : "") + (t.fee_mode === "maker" ? " \u00b7 maker entry" : "") + "</div>" +
        '<p class="reason"><b>Exit:</b> ' + esc(t.exit_reason) + "</p></article>";
    }).join("") : '<div class="empty">No closed trades yet. A trade is listed here once the bot sells.</div>';

    var ai = b.ai || {};
    if (ai.note) {
      $("bot-ai").innerHTML = '<div class="ai-head"><span class="tag info">AI note</span>' + (ai.at ? '<span class="muted small"> ' + shortTime(ai.at) + "</span>" : "") + "</div>" +
        '<div class="ai-note">' + esc(ai.note) + "</div>" +
        '<div class="muted small">From ' + esc(ai.headlines) + " headline(s) \u00b7 " + esc(ai.tokens) + " tokens \u00b7 " + esc(ai.model || "") +
        ". For reading only: this note does not change buy or sell decisions.</div>";
    } else {
      $("bot-ai").innerHTML = '<b>AI notes are off.</b> ' + (ai.enabled ? "No new headlines since the last note." : "Add the AI_API_KEY secret to turn them on.") +
        ' Raw headlines are shown below. For reading only: news does not change buy or sell decisions.';
    }
    $("bot-news").innerHTML = (b.news || []).length ? b.news.map(function (n) {
      return '<article class="newsitem"><div class="news-title">' + esc(n.title) + "</div>" +
        '<div class="muted small">' + esc(n.source || "news") + (n.published ? " \u00b7 " + esc(String(n.published).replace(/^[A-Za-z]{3}, /, "")) : "") +
        (n.matched ? " \u00b7 about " + esc(n.matched) : "") + "</div></article>";
    }).join("") : '<div class="empty">No news yet. Headlines are fetched a few times an hour.</div>';

    $("bot-log").innerHTML = (b.recent_log || []).length ? b.recent_log.slice().reverse().map(function (r) {
      var tagCls = "info", tagTxt = esc(r.kind);
      if (r.kind === "trade") { tagCls = r.action === "BUY" ? "buy" : "sell"; tagTxt = r.action === "BUY" ? "Bought" : "Sold"; }
      if (r.action === "LIQUIDATION") { tagCls = "stop"; tagTxt = "Liquidation"; }
      else if (r.action === "SHORT") { tagCls = "sell"; tagTxt = "Shorted"; }
      else if (r.action === "LIMIT" || r.action === "CANCEL") { tagCls = "info"; tagTxt = r.action === "LIMIT" ? "Limit order" : "Cancelled"; }
      else if (r.kind === "error") { tagCls = "err"; tagTxt = "Error"; }
      else if (r.kind === "ai") { tagCls = "info"; tagTxt = r.action === "AI_OFF" ? "AI off" : "AI"; }
      else if (r.kind === "news") { tagCls = "info"; tagTxt = "News"; }
      else if (r.action === "PAUSED" || r.action === "PAUSE") { tagCls = "pause"; tagTxt = "Paused"; }
      else if (r.kind === "skip") { tagTxt = "Skip"; }
      else if (r.kind === "check") { tagTxt = "Check"; }
      else if (r.kind === "system") { tagTxt = "Bot"; }
      return '<div class="log-entry"><div class="meta">' + esc(r.ts ? r.ts.replace("T", " ").replace("Z", " UTC") : "") + " \u00b7 " + esc(r.pair) +
        ' <span class="tag ' + tagCls + '">' + tagTxt + "</span></div>" +
        '<div class="txt">' + esc(r.reason) + "</div></div>";
    }).join("") : '<div class="muted">No decisions logged yet.</div>';
  }

  var lastData = null;
  var currentBotId = null;
  var editAggTouched = false;

  // Dashboard control: create, edit and restart bots through the GitHub API.
  // The owner's token stays in this browser localStorage only.
  var GH_REPO = "mkuhtze-code/kraken-paper-bot";
  var GH_BRANCH = "main";
  var GH_API = "https://api.github.com/repos/" + GH_REPO + "/contents/";
  var REGISTRY_URL = GH_API + "data/bots.json";
  var TOKEN_KEY = "paperbot_github_token";
  var TOKEN_HELP = "The GitHub token is missing or lacks Contents read/write on this repo. Make a fine-grained token for this repo with Contents: Read and write (and Metadata: Read-only) and paste it in Dashboard control.";
  var MARKET_INFO = {
    crypto: { label: "Crypto", symbols: ["BTC/USD", "ETH/USD", "XRP/USD", "SOL/USD", "ADA/USD", "DOGE/USD", "AVAX/USD", "LINK/USD", "DOT/USD", "LTC/USD", "BCH/USD"], timeframes: ["15m", "1h", "4h", "1d"], defaultTf: "4h" },
    forex: { label: "Forex", symbols: ["EUR/USD", "GBP/USD", "USD/JPY"], timeframes: ["15m", "1h", "4h", "1d"], defaultTf: "1d" },
    stock: { label: "Stocks", symbols: ["NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "SPY"], timeframes: ["1d"], defaultTf: "1d" }
  };

  function getToken() { try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (e) { return ""; } }
  function saveTokenValue(value) {
    try { if (value) localStorage.setItem(TOKEN_KEY, value); else localStorage.removeItem(TOKEN_KEY); return true; }
    catch (e) { return false; }
  }
  function b64encode(text) { return btoa(unescape(encodeURIComponent(text))); }
  function b64decode(text) {
    var bin = atob(String(text || "").replace(/\s/g, ""));
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    if (typeof TextDecoder !== "undefined") return new TextDecoder("utf-8").decode(bytes);
    return decodeURIComponent(escape(bin));
  }
  function ghHeaders(needAuth) {
    var h = { "Accept": "application/vnd.github+json", "Content-Type": "application/json" };
    var tok = getToken();
    if (needAuth && !tok) throw new Error(TOKEN_HELP + " [No token saved in this browser.]");
    if (tok) h.Authorization = "Bearer " + tok;
    return h;
  }
  function ghErrorDetail(res, j) {
    var msg = j && j.message ? String(j.message) : "";
    return "HTTP " + res.status + (msg ? " " + msg : "");
  }
  function ghErrorMessage(res, j) {
    if (res.status === 401 || res.status === 403 || res.status === 404) return TOKEN_HELP + " [" + ghErrorDetail(res, j) + "]";
    if (res.status === 409) return "data/bots.json changed in the meantime. Try again.";
    return (j && j.message) || ("GitHub HTTP " + res.status);
  }
  function readRegistry() {
    return fetch(REGISTRY_URL + "?ref=" + GH_BRANCH + "&t=" + Date.now(), { cache: "no-store", headers: ghHeaders(false) })
      .then(function (res) {
        return res.json().catch(function () { return null; }).then(function (j) {
          if (!res.ok) throw new Error(res.status === 404 ? "data/bots.json was not found on GitHub." : ghErrorMessage(res, j));
          return j;
        });
      })
      .then(function (j) { return { doc: JSON.parse(b64decode(j.content)), sha: j.sha }; });
  }
  function writeRegistry(doc, sha, message) {
    var headers = ghHeaders(true);
    return fetch(REGISTRY_URL, {
      method: "PUT", headers: headers,
      body: JSON.stringify({ message: message, content: b64encode(JSON.stringify(doc, null, 2) + "\n"), sha: sha, branch: GH_BRANCH })
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (j) {
        if (!res.ok) throw new Error(ghErrorMessage(res, j));
        return j;
      });
    });
  }
  function ghGetFile(path) {
    return fetch(GH_API + path + "?ref=" + GH_BRANCH + "&t=" + Date.now(), { cache: "no-store", headers: ghHeaders(false) })
      .then(function (res) {
        if (res.status === 404) return null;
        return res.json().catch(function () { return null; }).then(function (j) {
          if (!res.ok) throw new Error(ghErrorMessage(res, j));
          return { text: b64decode(j.content), sha: j.sha };
        });
      });
  }
  function ghListDir(path) {
    return fetch(GH_API + path + "?ref=" + GH_BRANCH + "&t=" + Date.now(), { cache: "no-store", headers: ghHeaders(false) })
      .then(function (res) {
        if (res.status === 404) return [];
        return res.json().catch(function () { return null; }).then(function (j) {
          if (!res.ok) throw new Error(ghErrorMessage(res, j));
          return Array.isArray(j) ? j : [];
        });
      });
  }
  function ghPutFile(path, text, message) {
    var headers = ghHeaders(true);
    return fetch(GH_API + path, {
      method: "PUT", headers: headers,
      body: JSON.stringify({ message: message, content: b64encode(text), branch: GH_BRANCH })
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (j) {
        if (!res.ok) throw new Error(ghErrorMessage(res, j));
        return j;
      });
    });
  }
  function ghPutFileWithSha(path, text, message, sha) {
    var headers = ghHeaders(true);
    var body = { message: message, content: b64encode(text), branch: GH_BRANCH };
    if (sha) body.sha = sha;
    return fetch(GH_API + path, {
      method: "PUT", headers: headers, body: JSON.stringify(body)
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (j) {
        if (!res.ok) throw new Error(ghErrorMessage(res, j));
        return j;
      });
    });
  }
  function ghDispatchWorkflow(file, inputs) {
    var tok = getToken();
    if (!tok) throw new Error("Save a GitHub token in Settings first. Running server tools needs a token with Actions: Read and write.");
    return fetch("https://api.github.com/repos/" + GH_REPO + "/actions/workflows/" + file + "/dispatches", {
      method: "POST",
      headers: { "Accept": "application/vnd.github+json", "Content-Type": "application/json", "Authorization": "Bearer " + tok },
      body: JSON.stringify({ ref: GH_BRANCH, inputs: inputs || {} })
    }).then(function (res) {
      if (res.status === 204) return true;
      return res.json().catch(function () { return null; }).then(function (j) {
        throw new Error((j && j.message) || ("GitHub HTTP " + res.status));
      });
    });
  }
  function runServerTool(botId, action, resultId) {
    if (!botId) { setText(resultId, "Pick a bot first.", true); return; }
    setText(resultId, "Starting " + action + " for " + botId + " on the server...", false);
    ghDispatchWorkflow("bot-tools.yml", { bot_id: botId, action: action }).then(function () {
      setText(resultId, "Started on the server for " + botId + " (" + action + "). The result is committed to the dashboard, usually in under a minute. Tap Refresh now shortly.", false);
    }).catch(function (e) {
      setText(resultId, "Could not start: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }

  function ghDeleteFile(path, sha, message) {
    var headers = ghHeaders(true);
    return fetch(GH_API + path, {
      method: "DELETE", headers: headers,
      body: JSON.stringify({ message: message, sha: sha, branch: GH_BRANCH })
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (j) {
        if (!res.ok) throw new Error(ghErrorMessage(res, j));
        return j;
      });
    });
  }
  function setText(id, text, bad) {
    var el = $(id);
    if (!el) return;
    el.textContent = text || "";
    el.className = "refresh-result small" + (bad ? " bad" : "");
  }
  function slugId(name) {
    var base = String(name || "bot").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
    if (base.length < 2) base = "bot-" + base;
    return base.slice(0, 26);
  }

  // ---------------------------------------------------------------------
  // Strategy library (single source: docs/data/strategies.json, copied from
  // strategies.json). Create/edit and the bot page read the same list.
  // ---------------------------------------------------------------------
  var STRATEGY_DOC = null, STRATEGY_LOADING = null;
  var SETTING_LABELS = {
    ma_period: "Entry average (bars)", breakout: "Breakout lookback (bars)", slope_lb: "Slope lookback (bars)",
    exit_ma: "Exit average (bars)", stop_mode: "Stop type", stop_value: "Stop size",
    atr_period: "ATR period (bars)", volume_lookback: "Volume average (bars)",
    volume_factor: "Volume factor", volume_direction: "Volume direction agreement",
    band_candle_minutes: "Band candle size (minutes)", band_candles: "Band candles",
    stop_atr: "ATR multiple for stop", exit_mode: "Exit rule", max_band_atr: "Max band width (ATR)",
    entry_mode: "Entry trigger", filter_ma: "4h filter average (bars)",
    filter_slope_lb: "4h filter slope lookback (bars)", pullback: "Pullback candles"
  };
  function loadStrategyLib() {
    if (STRATEGY_DOC) return Promise.resolve(STRATEGY_DOC);
    if (STRATEGY_LOADING) return STRATEGY_LOADING;
    STRATEGY_LOADING = fetch("data/strategies.json?t=" + Date.now()).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (doc) {
      STRATEGY_DOC = doc;
      refreshStrategyForms();
      return doc;
    }).catch(function () { return null; });
    return STRATEGY_LOADING;
  }
  function strategyList() { return (STRATEGY_DOC && STRATEGY_DOC.strategies) || []; }
  function strategyById(id) {
    var list = strategyList();
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i];
    return null;
  }
  function strategyEngine(st) { return st ? st.engine : "trend"; }
  function strategyIdForBot(b) {
    if (!b) return "trend-breakout";
    if (b.strategy_id) return b.strategy_id;
    if (b.settings && b.settings.strategy_id) return b.settings.strategy_id;
    var eng = b.strategy || "trend";
    if (eng === "daytrade") return "daytrade";
    if (eng === "orb") return "orb";
    if (eng === "volume-breakout") return "crypto-volume-breakout";
    return (STRATEGY_DOC && STRATEGY_DOC.default_strategy) || "trend-breakout";
  }
  function strategyForBot(b) {
    var st = strategyById(strategyIdForBot(b));
    if (st) return st;
    var eng = (b && b.strategy) || "trend";
    var list = strategyList();
    for (var i = 0; i < list.length; i++) if (list[i].engine === eng) return list[i];
    return null;
  }
  function strategyChoices(market) {
    return strategyList().filter(function (s) {
      return s.engine !== "buy-hold" && s.bot_available !== false && s.status === "passed on unseen data" &&
        (!market || (s.markets || []).indexOf(market) >= 0);
    });
  }
  function strategyOptionLabel(st) { return st.name + " \u00b7 " + st.status; }
  function strategyStatusText(st) {
    if (!st) return "Strategy list is not loaded yet. Reload the page.";
    return "Status: " + st.status + ". " + (st.status_line || "");
  }
  function renderStrategyFields(container, st, values, prefix) {
    if (!container) return;
    container.innerHTML = "";
    if (!st) return;
    (st.settings || []).forEach(function (x) {
      var val = values && values[x.name] != null ? values[x.name] : x.default;
      var row = document.createElement("label");
      row.title = x.help || "";
      row.appendChild(document.createTextNode((SETTING_LABELS[x.name] || x.name) + " "));
      var ctl;
      if (x.type === "choice") {
        ctl = document.createElement("select");
        (x.values || []).forEach(function (v) {
          var o = document.createElement("option");
          o.value = String(v); o.textContent = String(v);
          ctl.appendChild(o);
        });
        ctl.value = String(val);
      } else if (x.type === "bool") {
        ctl = document.createElement("select");
        var off = document.createElement("option"); off.value = "off"; off.textContent = "Off";
        var on = document.createElement("option"); on.value = "on"; on.textContent = "On";
        ctl.appendChild(off); ctl.appendChild(on);
        ctl.value = val ? "on" : "off";
      } else {
        ctl = document.createElement("input");
        ctl.type = "number";
        ctl.inputMode = x.type === "int" ? "numeric" : "decimal";
        ctl.step = x.type === "int" ? "1" : "0.1";
        if (x.min != null) ctl.min = String(x.min);
        if (x.max != null) ctl.max = String(x.max);
        ctl.value = String(val);
      }
      ctl.id = prefix + x.name;
      ctl.setAttribute("data-setting", x.name);
      row.appendChild(ctl);
      container.appendChild(row);
    });
  }
  function readStrategyFields(container, st) {
    var out = {};
    if (!container || !st) return out;
    var schema = {};
    (st.settings || []).forEach(function (x) { schema[x.name] = x; });
    container.querySelectorAll("[data-setting]").forEach(function (ctl) {
      var name = ctl.getAttribute("data-setting");
      var x = schema[name];
      if (!x) return;
      var raw = ctl.value;
      if (x.type === "choice") { out[name] = raw; return; }
      if (x.type === "bool") { out[name] = raw === "on"; return; }
      var n = Number(raw);
      if (raw === "" || !isFinite(n)) return;
      out[name] = x.type === "int" ? Math.round(n) : n;
    });
    return out;
  }
  function fillStrategySelect(sel, choices, keepId) {
    if (!sel) return;
    sel.innerHTML = choices.map(function (s) {
      return '<option value="' + esc(s.id) + '">' + esc(strategyOptionLabel(s)) + "</option>";
    }).join("");
    if (keepId && strategyById(keepId) && choices.some(function (s) { return s.id === keepId; })) sel.value = keepId;
    else if (choices.length) sel.value = choices[0].id;
  }
  function refreshStrategyForms() {
    if ($("new-market")) { populateCreateStrategies(true); }
    if (currentBotId && lastData) {
      var bot = (lastData.bots || []).filter(function (x) { return x.id === currentBotId; })[0];
      if (bot) renderEditStrategy(bot, true);
    }
    if (lastData && currentBotId) {
      var b = (lastData.bots || []).filter(function (x) { return x.id === currentBotId; })[0];
      if (b && $("bot-rules")) renderBot(lastData, currentBotId);
    }
  }
  function populateCreateStrategies(keep) {
    var marketSel = $("new-market"), stSel = $("new-strategy");
    if (!marketSel || !stSel) return;
    var prev = keep ? stSel.value : "";
    var choices = strategyChoices(marketSel.value);
    fillStrategySelect(stSel, choices, prev || "trend-breakout");
    var st = strategyById(stSel.value);
    var statusEl = $("new-strategy-status");
    if (statusEl) statusEl.textContent = strategyStatusText(st);
    // Keep the chosen strategy's settings; reuse current typed values if keeping the same one.
    var existing = {};
    if (keep && st && $("new-strategy-settings")) existing = readStrategyFields($("new-strategy-settings"), st);
    renderStrategyFields($("new-strategy-settings"), st, existing, "new-rule-");
    var note = $("new-asset-note");
    if (note) note.textContent = marketName(marketSel.value) + " \u00b7 " + $("new-symbol").value + " \u00b7 " + tfShort($("new-timeframe").value) + " \u00b7 " + (st ? st.name : "strategy");
  }
  function resetRuleValuesForStrategy(strategyId) {
    var st = strategyById(strategyId);
    return st || null;
  }

  function fillCreateOptions(keep) {
    var marketSel = $("new-market"), symSel = $("new-symbol"), tfSel = $("new-timeframe");
    if (!marketSel || !symSel || !tfSel) return;
    var info = MARKET_INFO[marketSel.value] || MARKET_INFO.crypto;
    var prevSym = keep ? symSel.value : "";
    var prevTf = keep ? tfSel.value : "";
    symSel.innerHTML = info.symbols.map(function (s) { return '<option value="' + esc(s) + '">' + esc(s) + "</option>"; }).join("");
    tfSel.innerHTML = info.timeframes.map(function (t) { return '<option value="' + esc(t) + '">' + esc(tfShort(t)) + "</option>"; }).join("");
    if (prevSym && info.symbols.indexOf(prevSym) >= 0) symSel.value = prevSym;
    if (prevTf && info.timeframes.indexOf(prevTf) >= 0) tfSel.value = prevTf; else tfSel.value = info.defaultTf;
    var note = $("new-asset-note");
    if (note) note.textContent = marketName(marketSel.value) + " \u00b7 " + symSel.value + " \u00b7 " + tfShort(tfSel.value);
    populateCreateStrategies(false);
  }
  function readRaw(id) { var el = $(id); return el ? String(el.value == null ? "" : el.value).trim() : ""; }
  function readNum(id) { var raw = readRaw(id); return raw === "" ? NaN : Number(raw); }
  function validateCommonFields(v) {
    if (!v.name) return "Give the bot a name.";
    var info = MARKET_INFO[v.market];
    if (!info) return "Pick a market: crypto, forex or stock.";
    if (v.checkSymbol && info.symbols.indexOf(v.symbol) < 0) return "No data for " + (v.symbol || "that asset") + " in " + info.label + ". Pick one of: " + info.symbols.join(", ") + ".";
    if (info.timeframes.indexOf(v.timeframe) < 0) return "No " + (v.timeframe || "that") + " data for " + info.label + " bots. Use: " + info.timeframes.join(", ") + ".";
    if (v.strategy === "daytrade" && v.timeframe !== "15m") return "A day trade bot uses 15m candles with a 4h trend filter. Set the timeframe to 15m.";
    if (v.strategy === "orb" && v.timeframe !== "15m") return "An ORB bot uses 15m candles.";
    if (!isFinite(v.wallet) || v.wallet <= 0) return "Starting money must be greater than $0.";
    if (v.durationRaw !== "" && (!isFinite(Number(v.durationRaw)) || Number(v.durationRaw) <= 0)) return "Run days must be greater than 0, or leave it empty for no limit.";
    if (v.capRaw !== "" && (!isFinite(Number(v.capRaw)) || Number(v.capRaw) <= 0)) return "Loss cap must be greater than $0, or leave it empty for no cap.";
    if (v.riskMode !== "pct" && v.riskMode !== "usd") return "Risk unit must be percent or dollars.";
    if (!isFinite(v.riskValue) || v.riskValue <= 0) return "Risk per trade must be greater than 0.";
    if (v.riskMode === "pct" && v.riskValue > 10) return "Risk per trade in percent must be at most 10% of equity.";
    if (!isFinite(v.leverage) || v.leverage < 1) return "Leverage must be between 1 and " + v.maxAllowed + ".";
    if (v.leverage > v.maxAllowed) return "Leverage " + v.leverage + " is above the maximum of " + v.maxAllowed + "x" + (v.ceilingNote || "") + ".";
    if (v.leverage > v.leverageMax) return "Leverage " + v.leverage + " is above this bot's leverage ceiling of " + v.leverageMax + "x.";
    if (v.feeMode !== "maker" && v.feeMode !== "taker") return "Fee mode must be maker or taker.";
    if (v.slippageMode !== "none" && v.slippageMode !== "measured") return "Slippage mode must be measured or none.";
    return "";
  }
  function validateCreate() {
    var sid = readRaw("new-strategy");
    var stDef = strategyById(sid);
    if (!stDef) return "Pick a strategy.";
    var tf = readRaw("new-timeframe");
    if ((stDef.timeframes || []).indexOf(tf) < 0) return stDef.name + " works on " + stDef.timeframes.join(", ") + " candles, not " + (tf || "that timeframe") + ".";
    if ((stDef.markets || []).indexOf(readRaw("new-market")) < 0) return stDef.name + " works on " + stDef.markets.join(", ") + " only.";
    var sliceRaw = readRaw("new-pool-slice");
    var slice = sliceRaw === "" ? 0 : Number(sliceRaw);
    if (!isFinite(slice) || slice < 0) return "Pool slice must be $0 or more.";
    var pid = readRaw("new-profile-select");
    if (pid && !(slice > 0)) return "Enter a pool slice from the $50,000 pool to create a bot from a saved profile.";
    if (slice > 0 && lastData && lastData.pool && slice > Number(lastData.pool.free_cash || 0) + 1e-9) {
      return "Slice " + usd(slice) + " is more than the " + usd(lastData.pool.free_cash || 0) + " pool free cash.";
    }
    return validateCommonFields({
      name: readRaw("new-name"), market: readRaw("new-market"), symbol: readRaw("new-symbol"),
      timeframe: readRaw("new-timeframe"), checkSymbol: true, strategy: strategyEngine(stDef),
      wallet: slice > 0 ? slice : readNum("new-wallet"), durationRaw: readRaw("new-duration"), capRaw: readRaw("new-cap"),
      riskMode: readRaw("new-risk-mode"), riskValue: readNum("new-risk-value"),
      leverage: readNum("new-leverage"), leverageMax: aggApply(readRaw("new-aggressiveness"), 5).leverage_max, maxAllowed: 5,
      ceilingNote: " for a new bot", feeMode: readRaw("new-fee-mode"), slippageMode: readRaw("new-slippage-mode")
    });
  }
  var tuningCreate = false, tuningEdit = false;
  function autoLib() { return typeof window !== "undefined" ? window.AutoTune : null; }
  function tuneFailedFallback(reason) {
    var lib = autoLib();
    if (lib) return lib.failedOutcome(reason);
    return { action: "failed", summary: "The search did not finish (" + String(reason || "error") + "), so your values were used.", assigned: {}, changes: [], verdict: "error" };
  }
  function tuneRecordCreate(outcome, nowIso) {
    var lib = autoLib();
    if (lib) return lib.recordForCreate(outcome, nowIso);
    return { source: "dashboard-auto-tune", at: nowIso, action: (outcome && outcome.action) || "failed", summary: (outcome && outcome.summary) || "The search did not finish, so your values were used.", assigned: {}, verdict: (outcome && outcome.verdict) || "" };
  }
  function tuneRecordEdit(existing, outcome, nowIso) {
    var lib = autoLib();
    if (lib) return lib.recordForEdit(existing, outcome, nowIso);
    return { source: "dashboard-auto-tune", at: nowIso, action: (outcome && outcome.action) || "failed", summary: (outcome && outcome.summary) || "The search did not finish, so your values were used.", assigned: (existing && existing.assigned) || {}, verdict: (outcome && outcome.verdict) || "" };
  }
  function runAutoTuneWorker(req) {
    return new Promise(function (resolve) {
      var lib = autoLib();
      if (!lib) { resolve(tuneFailedFallback("auto-tune is not loaded")); return; }
      var settled = false, worker = null, timer = null;
      function finish(out) {
        if (settled) return;
        settled = true;
        if (timer) clearTimeout(timer);
        if (worker) { try { worker.terminate(); } catch (e) {} }
        resolve(out);
      }
      if (typeof Worker === "undefined") { finish(lib.failedOutcome("this browser has no background worker")); return; }
      try { worker = new Worker("auto-tune-worker.js?v=2"); }
      catch (e) { finish(lib.failedOutcome(e && e.message ? e.message : "worker error")); return; }
      timer = setTimeout(function () { finish(lib.failedOutcome("timed out")); }, Math.max(1000, Number(req.timeoutMs) || 30000));
      worker.onmessage = function (ev) {
        var d = ev.data || {};
        if (d.ok && d.result) finish(d.result);
        else finish(lib.failedOutcome(d.error || "worker error"));
      };
      worker.onerror = function (ev) { finish(lib.failedOutcome((ev && ev.message) || "worker error")); };
      worker.postMessage({ seriesIds: req.seriesIds, baseSettings: req.baseSettings, isOrb: !!req.isOrb, strategyId: req.strategyId || null, startTs: req.startTs, endTs: req.endTs });
    });
  }
  function runAutoTuneFor(inputs) {
    var lib = autoLib();
    if (!lib) return Promise.resolve(tuneFailedFallback("auto-tune is not loaded"));
    return Promise.resolve().then(function () {
      var strategy = inputs.strategy || "trend";
      var prof = inputs.profile || "";
      var sid = inputs.strategyId || null;
      var stDef = sid ? strategyById(sid) : null;
      if (stDef) strategy = strategyEngine(stDef);
      if (strategy === "daytrade" || prof.indexOf("crypto-daytrade") === 0) {
        if (prof === "crypto-daytrade-median") return lib.skippedOutcome("The search was skipped for this fixed paper test, so its settings were not changed.");
        return lib.skippedOutcome("The search was skipped for this day-trade rule, so your values were used.");
      }
      if (strategy !== "trend" && strategy !== "orb") return lib.skippedOutcome("The search was skipped for this rule, so your values were used.");
      return loadAssetIndex().then(function (index) {
        if (!index) return lib.failedOutcome("history index unavailable");
        var sel = lib.seriesIdsFor(index, { symbols: inputs.symbols || [], timeframe: inputs.timeframe, market: inputs.market });
        if (!sel.ok) {
          if (sel.missing && sel.missing.length) return lib.noHistoryOutcome(sel.missing, inputs.timeframe);
          return lib.failedOutcome(sel.reason || "history range unavailable");
        }
        var baseSettings;
        try { baseSettings = lib.buildSearchSettings(inputs); }
        catch (e) { return lib.failedOutcome(e && e.message ? e.message : "bad search settings"); }
        var isOrb = strategy === "orb" || prof === "forex-orb";
        return runAutoTuneWorker({
          seriesIds: sel.ids, baseSettings: baseSettings, isOrb: isOrb, strategyId: sid,
          startTs: sel.startTs, endTs: sel.endTs,
          timeoutMs: inputs.timeoutMs || (isOrb ? 120000 : 90000)
        });
      });
    }).catch(function (e) { return lib.failedOutcome(e && e.message ? e.message : "error"); });
  }
  function createBotFromForm() {
    if (tuningCreate) return;
    var err = validateCreate();
    if (err) { setText("create-result", err, true); return; }
    var name = readRaw("new-name");
    var market = readRaw("new-market");
    var symbol = readRaw("new-symbol");
    var timeframe = readRaw("new-timeframe");
    var wallet = readNum("new-wallet");
    var sliceRaw = readRaw("new-pool-slice");
    var slice = sliceRaw === "" ? 0 : Number(sliceRaw);
    var savedProfileId = readRaw("new-profile-select");
    var savedProfile = savedProfileId ? savedProfileById(savedProfileId) : null;
    if (slice > 0) wallet = slice;
    var durRaw = readRaw("new-duration");
    var capRaw = readRaw("new-cap");
    var aggressiveness = aggLevel(readRaw("new-aggressiveness"));
    var agg = aggApply(aggressiveness, 5);
    var riskMode = readRaw("new-risk-mode");
    var riskInput = readNum("new-risk-value");
    var leverage = Math.min(readNum("new-leverage"), agg.leverage_max);
    var feeMode = readRaw("new-fee-mode");
    var slippageMode = readRaw("new-slippage-mode");
    var tf = timeframe;
    var chosenSt = strategyById(readRaw("new-strategy"));
    var chosenSid = chosenSt ? chosenSt.id : "trend-breakout";
    var chosenEngine = strategyEngine(chosenSt);
    var chosenSettings = readStrategyFields($("new-strategy-settings"), chosenSt);
    if (chosenEngine === "trend" && chosenSid === "trend-volume-gated") chosenSettings.volume_gate = true;
    var source = market === "crypto" ? "kraken" : (market === "stock" ? "yahoo" : (tf === "1d" ? "yahoo" : "histdata"));
    var profile = chosenEngine === "daytrade" ? "crypto-daytrade" : (chosenEngine === "orb" ? "forex-orb" : market);
    if (savedProfile && savedProfile.settings) {
      if (savedProfile.settings.data_source) source = savedProfile.settings.data_source;
      if (savedProfile.settings.profile) profile = savedProfile.settings.profile;
    }
    var newRiskValue = riskMode === "pct" ? riskInput / 100 : riskInput;
    var tuneInputs = {
      market: market, profile: profile, strategy: chosenEngine, strategyId: chosenSid,
      symbols: [symbol], timeframe: tf,
      wallet: wallet, riskMode: riskMode, riskValue: newRiskValue, leverage: leverage, leverageMax: agg.leverage_max,
      feeMode: feeMode, slippageMode: slippageMode, profileSettings: chosenSettings
    };
    tuningCreate = true;
    var btn = $("create-bot-btn");
    if (btn) { btn.disabled = true; btn.textContent = "Tuning settings on history..."; }
    setText("create-result", "Tuning settings on history... Thorough search over all rule fields. This can take 10 to 60 seconds.", false);
    var outcome = null;
    var id = null;
    runAutoTuneFor(tuneInputs).then(function (out) {
      outcome = out || tuneFailedFallback("no result");
      setText("create-result", "Saving the new bot...", false);
      return readRegistry();
    }).then(function (r) {
      var ids = (r.doc.bots || []).map(function (b) { return b.id; });
      var base = slugId(name); id = base; var n = 2;
      while (ids.indexOf(id) >= 0) { id = base.slice(0, 24) + "-" + n; n++; }
      var nowIso = new Date().toISOString().slice(0, 19) + "Z";
      var entry = { id: id, name: name, market: market, symbol: symbol, data_source: source, timeframe: tf,
        enabled: true, wallet: wallet, profile: profile, strategy: chosenEngine, strategy_id: chosenSid,
        leverage: leverage, leverage_max: agg.leverage_max,
        risk_mode: riskMode, risk_value: newRiskValue,
        aggressiveness: aggressiveness, drawdown_pause_pct: agg.drawdown_pause_pct,
        maker_entry: feeMode === "maker", slippage_mode: slippageMode,
        auto_tune: tuneRecordCreate(outcome, nowIso) };
      if (savedProfile && savedProfile.settings) {
        var ps = savedProfile.settings;
        PROFILE_KEYS.forEach(function (k) {
          if (ps[k] !== undefined && ps[k] !== null) entry[k] = ps[k];
        });
        entry.saved_profile_id = savedProfile.id;
        // Form choices win over the saved copy for the main settings.
        entry.market = market; entry.symbol = symbol; entry.data_source = source; entry.timeframe = tf;
        entry.profile = profile; entry.strategy = chosenEngine; entry.strategy_id = chosenSid;
        entry.leverage = leverage; entry.leverage_max = agg.leverage_max;
        entry.risk_mode = riskMode; entry.risk_value = newRiskValue;
        entry.maker_entry = feeMode === "maker"; entry.slippage_mode = slippageMode;
        entry.id = id; entry.name = name; entry.wallet = wallet; entry.enabled = true;
      }
      Object.keys(chosenSettings).forEach(function (k) { entry[k] = chosenSettings[k]; });
      if (durRaw !== "" && durRaw != null) entry.duration_days = Number(durRaw);
      if (capRaw !== "" && capRaw != null) entry.loss_cap_usd = Number(capRaw);
      r.doc.bots = (r.doc.bots || []).concat([entry]);
      return writeRegistry(r.doc, r.sha, "bot: add " + id + " from dashboard").then(function () {
        if (!(slice > 0)) return null;
        return ghGetFile("data/pool.json").then(function (file) {
          if (!file) throw new Error("data/pool.json was not found on GitHub.");
          var pdoc;
          try { pdoc = JSON.parse(file.text); } catch (e) { throw new Error("data/pool.json is not valid JSON: " + e.message); }
          pdoc.version = pdoc.version || 1;
          pdoc.allocations = pdoc.allocations || {};
          var total = Number(pdoc.total || 50000), used = 0;
          Object.keys(pdoc.allocations).forEach(function (k) { used += Number(pdoc.allocations[k] || 0); });
          var free = total - used;
          if (slice > free + 1e-9) throw new Error("Slice " + usd(slice) + " is more than the " + usd(free) + " pool free cash. The bot was added; lower its slice in Fixed equity pool.");
          pdoc.allocations[id] = slice;
          pdoc.updated_at = new Date().toISOString();
          return ghPutFileWithSha("data/pool.json", JSON.stringify(pdoc, null, 2) + "\n",
            "pool: allocate slice to " + id, file.sha);
        });
      });
    }).then(function () {
      setText("create-result", "Created " + name + (slice > 0 ? " with a " + usd(slice) + " pool slice" : "") + ". " + outcome.summary + " It starts on the next check (within 5 minutes).", false);
    }).catch(function (e) {
      setText("create-result", "Could not create the bot: " + (e && e.message ? e.message : "unknown error"), true);
    }).then(function () {
      tuningCreate = false;
      if (btn) { btn.disabled = false; btn.textContent = "Create bot"; }
      load();
    });
  }
  function fmtChangeVal(v) {
    if (v == null) return "(none)";
    if (Array.isArray(v)) return v.join(", ");
    if (v === true) return "true";
    if (v === false) return "false";
    return String(v);
  }
  function renderAutoTune(b) {
    var el = $("bot-auto-tune");
    if (!el) return;
    var at = (b && b.auto_tune) || (b && b.settings && b.settings.auto_tune) || null;
    if (!at) { el.textContent = "No auto-tune record yet. Saving runs the history search."; return; }
    var lib = autoLib();
    var assigned = at.assigned || {};
    var parts = [];
    if (at.summary) parts.push(at.summary);
    if (lib && Object.keys(assigned).length) {
      var isOrb = b.strategy === "orb" || b.profile === "forex-orb";
      var desc = lib.describeAssigned(assigned, lib.profileSettingsForBot(b), isOrb);
      if (desc && parts.join(" ").indexOf(desc) < 0) parts.push("Auto-assigned: " + desc + ".");
    }
    if (at.at) parts.push("Recorded " + String(at.at).replace("T", " ").replace("Z", " UTC") + ".");
    el.textContent = parts.join(" ");
  }
  function renderRecentChanges(b) {
    var box = $("bot-recent-changes");
    if (!box) return;
    var list = (b.recent_changes || []).slice().reverse();
    if (!list.length) { box.innerHTML = '<div class="muted small">No setting changes recorded yet. Changes are logged on the next check.</div>'; return; }
    box.innerHTML = '<div class="table-wrap"><table class="sc-table"><thead><tr><th>Time</th><th>Field</th><th>Old</th><th>New</th></tr></thead><tbody>' +
      list.map(function (c) {
        return '<tr><td class="muted small">' + esc(String(c.time || "").replace("T", " ").replace("Z", "")) + '</td><td>' + esc(c.field || "") +
          '</td><td class="small">' + esc(fmtChangeVal(c.old)) + '</td><td class="small">' + esc(fmtChangeVal(c.new)) + '</td></tr>';
      }).join("") + '</tbody></table></div>';
  }
  function editValues(b) {
    var riskMode = b.risk_mode || (b.settings && b.settings.risk_mode) || "pct";
    var riskValue = b.risk_value != null ? b.risk_value : (b.settings && b.settings.risk_value);
    if (riskValue == null) riskValue = riskMode === "pct" ? 0.01 : 250;
    return {
      "bot-edit-name": b.name || "",
      "bot-edit-symbol": (b.symbols || [])[0] || "",
      "bot-edit-strategy": strategyIdForBot(b),
      "bot-edit-timeframe": b.timeframe || (b.settings && b.settings.timeframe) || "",
      "bot-edit-wallet": b.wallet != null ? b.wallet : b.starting_balance,
      "bot-edit-duration": b.duration_days == null ? "" : b.duration_days,
      "bot-edit-cap": b.loss_cap_usd == null ? "" : b.loss_cap_usd,
      "bot-edit-aggressiveness": aggForBot(b).level,
      "bot-edit-risk-mode": riskMode,
      "bot-edit-risk-value": riskMode === "pct" ? Number(riskValue) * 100 : riskValue,
      "bot-edit-leverage": b.leverage == null ? 1 : b.leverage,
      "bot-edit-fee-mode": b.maker_entry ? "maker" : "taker",
      "bot-edit-slippage-mode": b.slippage_mode || "none"
    };
  }
  function effectiveRuleValues(b, st) {
    var out = {};
    var stg = (b && b.settings) || {};
    ((st && st.settings) || []).forEach(function (x) {
      var name = x.name;
      var alias = x.alias;
      var v = stg[name];
      if (v == null && alias && stg[alias] != null) v = stg[alias];
      if (v == null && b && b[name] != null) v = b[name];
      if (v != null) out[name] = v;
    });
    // snapshot may store trend settings under the backtest names
    if (st && st.engine === "trend") {
      if (stg.ma_period != null) out.ma_period = stg.ma_period;
      if (stg.entry_ma != null && stg.ma_period == null) out.ma_period = stg.entry_ma;
      ["breakout", "slope_lb", "exit_ma", "stop_mode", "stop_value", "atr_period",
       "volume_gate", "volume_lookback", "volume_factor", "volume_direction"].forEach(function (k) {
        if (stg[k] != null && out[k] == null) out[k] = stg[k];
      });
    }
    if (st && st.engine === "daytrade") {
      if (stg.day_entry != null && out.entry_mode == null) out.entry_mode = stg.day_entry;
      if (stg.day_exit != null && out.exit_mode == null) out.exit_mode = stg.day_exit;
    }
    return out;
  }
  function renderEditStrategy(b, keepValues) {
    var sel = $("bot-edit-strategy");
    if (!sel) return;
    var oldId = sel.value;
    var choices = strategyChoices(b.market);
    fillStrategySelect(sel, choices, keepValues ? oldId : strategyIdForBot(b));
    var st = strategyById(sel.value);
    var statusEl = $("bot-edit-strategy-status");
    if (statusEl) statusEl.textContent = strategyStatusText(st);
    var vals = {};
    if (keepValues && oldId === sel.value) {
      vals = readStrategyFields($("bot-edit-strategy-settings"), strategyById(oldId));
    } else {
      vals = effectiveRuleValues(b, st);
    }
    renderStrategyFields($("bot-edit-strategy-settings"), st, vals, "bot-edit-rule-");
  }
  function populateEditForm(b) {
    var fresh = currentBotId !== b.id;
    currentBotId = b.id;
    editAggTouched = false;
    var info = MARKET_INFO[b.market] || MARKET_INFO.crypto;
    var symSel = $("bot-edit-symbol"), tfSel = $("bot-edit-timeframe");
    if (fresh) {
      if (symSel) {
        var single = (b.symbols || []).length === 1;
        var opts = (b.symbols || []).slice();
        if (single) info.symbols.forEach(function (s) { if (opts.indexOf(s) < 0) opts.push(s); });
        symSel.innerHTML = opts.map(function (s) { return '<option value="' + esc(s) + '">' + esc(s) + '</option>'; }).join("");
        symSel.disabled = !single;
        symSel.dataset.dirty = "";
      }
      if (tfSel) {
        tfSel.innerHTML = info.timeframes.map(function (t) { return '<option value="' + esc(t) + '">' + esc(tfShort(t)) + '</option>'; }).join("");
        tfSel.disabled = b.strategy === "daytrade" || b.strategy === "orb";
        tfSel.dataset.dirty = "";
      }
      var note = $("bot-edit-symbol-note");
      if (note) note.textContent = (b.symbols || []).length !== 1
        ? "Several assets: " + (b.symbols || []).join(", ") + ". Edit data/bots.json to change."
        : (b.strategy === "daytrade" ? "Day trade bot: timeframe stays 15m." : "");
      var vals = editValues(b);
      if (b.pool_member) vals["bot-edit-wallet"] = b.pool_slice == null ? "" : b.pool_slice;
      Object.keys(vals).forEach(function (id) {
        var el = $(id);
        if (el) { el.value = String(vals[id] == null ? "" : vals[id]); el.dataset.dirty = ""; }
      });
      if ($("bot-edit-wallet")) {
        $("bot-edit-wallet").disabled = !!b.pool_member;
        $("bot-edit-wallet").title = b.pool_member ? "Change this bot's slice in Fixed equity pool on the home dashboard." : "";
      }
      var agg = aggForBot(b);
      var aggNote = $("bot-edit-aggressiveness-note");
      if (aggNote) aggNote.textContent = agg.summary + (agg.explicit ? "" : " (default: this bot has no saved level yet)") +
        " The rule pass test is the same at every level.";
      editAggTouched = false;
      renderEditStrategy(b, false);
      var delConfirm = $("bot-delete-confirm");
      if (delConfirm) delConfirm.className = "hidden";
      setText("bot-delete-result", "", false);
      var delBtn = $("bot-delete-btn");
      if (delBtn) delBtn.disabled = false;
    } else {
      var vals2 = editValues(b);
      Object.keys(vals2).forEach(function (id) {
        var el = $(id);
        if (el && el.dataset.dirty !== "1") el.value = String(vals2[id] == null ? "" : vals2[id]);
      });
      if (!$("bot-edit-aggressiveness-note")) { /* no note yet */ }
    }
    renderRecentChanges(b);
  }
  function saveBotSettings() {
    if (!currentBotId || !lastData || tuningEdit) return;
    var bid = currentBotId;
    var botNow = (lastData.bots || []).filter(function (x) { return x.id === bid; })[0];
    if (!botNow) { setText("bot-edit-result", "This bot is not in the dashboard data. Reload first.", true); return; }
    if (botNow.scorecard_exempt && botNow.profile === "crypto-daytrade-median") {
      setText("bot-edit-result", "This fixed paper test cannot be changed from the dashboard.", true);
      return;
    }
    var multi = (botNow.symbols || []).length !== 1;
    var oldLevMax = Number(botNow.leverage_max || 5);
    var aggressiveness = editAggTouched ? aggLevel(readRaw("bot-edit-aggressiveness"))
      : (botNow.aggressiveness == null || botNow.aggressiveness === "" ? null : aggLevel(botNow.aggressiveness));
    var agg = aggressiveness ? aggApply(aggressiveness, oldLevMax)
      : { leverage_max: oldLevMax, drawdown_pause_pct: botNow.drawdown_pause_pct == null ? 25 : Number(botNow.drawdown_pause_pct) };
    var levMax = agg.leverage_max;
    var editLeverage = Math.min(readNum("bot-edit-leverage"), levMax);
    var v = {
      name: readRaw("bot-edit-name"), market: botNow.market,
      symbol: multi ? (botNow.symbols || [])[0] : readRaw("bot-edit-symbol"), checkSymbol: !multi,
      timeframe: readRaw("bot-edit-timeframe"), strategy: botNow.strategy,
      wallet: readNum("bot-edit-wallet"), durationRaw: readRaw("bot-edit-duration"), capRaw: readRaw("bot-edit-cap"),
      riskMode: readRaw("bot-edit-risk-mode"), riskValue: readNum("bot-edit-risk-value"),
      leverage: editLeverage,
      leverageMax: levMax, maxAllowed: botNow.market === "crypto" ? Math.min(50, levMax) : Math.min(5, levMax),
      ceilingNote: "", feeMode: readRaw("bot-edit-fee-mode"), slippageMode: readRaw("bot-edit-slippage-mode")
    };
    var err = validateCommonFields(v);
    if (err) { setText("bot-edit-result", err, true); return; }
    var newTf = (botNow.strategy === "daytrade" || botNow.strategy === "orb") ? (botNow.timeframe || "15m") : v.timeframe;
    var newSymbol = multi ? (botNow.symbols || [])[0] : v.symbol;
    var oldSymbol = (botNow.symbols || [])[0];
    var oldTf = botNow.timeframe || (botNow.settings && botNow.settings.timeframe);
    var symbolChanged = !multi && newSymbol !== oldSymbol;
    var tfChanged = newTf !== oldTf;
    var openPairs = (botNow.open_positions || []).map(function (p) { return p.pair; });
    var newRiskValue = v.riskMode === "pct" ? v.riskValue / 100 : v.riskValue;
    var editStId = readRaw("bot-edit-strategy") || strategyIdForBot(botNow);
    var editSt = strategyById(editStId);
    var editEngine = editSt ? strategyEngine(editSt) : (botNow.strategy || "trend");
    var editSettings = readStrategyFields($("bot-edit-strategy-settings"), editSt);
    if (editSt && (editSt.timeframes || []).indexOf(v.timeframe) < 0 && editSt.engine !== "daytrade" && editSt.engine !== "orb") {
      setText("bot-edit-result", editSt.name + " works on " + editSt.timeframes.join(", ") + " candles, not " + v.timeframe + ".", true); return;
    }
    v.strategy = editEngine;
    if (editSt && editEngine === "trend" && editStId === "trend-volume-gated") editSettings.volume_gate = true;
    var lib = autoLib();
    var tuneInputs = {
      market: botNow.market,
      profile: (editSt && editEngine === "daytrade") ? "crypto-daytrade" : ((editSt && editEngine === "orb") ? "forex-orb" : (botNow.profile || botNow.market)),
      strategy: editEngine || "trend",
      strategyId: editSt ? editSt.id : strategyIdForBot(botNow),
      profileSettings: editSettings,
      symbols: multi ? (botNow.symbols || []) : [newSymbol],
      timeframe: newTf,
      wallet: v.wallet, riskMode: v.riskMode, riskValue: newRiskValue,
      leverage: v.leverage, leverageMax: levMax,
      feeMode: v.feeMode, slippageMode: v.slippageMode
    };
    tuningEdit = true;
    var saveBtn = $("bot-save-settings");
    if (saveBtn) { saveBtn.disabled = true; saveBtn.textContent = "Tuning settings on history..."; }
    setText("bot-edit-result", "Tuning settings on history... Thorough search over all rule fields. This can take 10 to 60 seconds.", false);
    var outcome = null;
    runAutoTuneFor(tuneInputs).then(function (out) {
      outcome = out || tuneFailedFallback("no result");
      setText("bot-edit-result", "Saving...", false);
      return readRegistry();
    }).then(function (r) {
      var bot = null;
      (r.doc.bots || []).forEach(function (b) { if (b.id === bid) bot = b; });
      if (!bot) throw new Error("bot not found in data/bots.json (it may have been deleted)");
      var nowIso = new Date().toISOString().slice(0, 19) + "Z";
      var changes = [];
      var note = function (field, oldVal, newVal) {
        if (fmtChangeVal(oldVal) !== fmtChangeVal(newVal)) changes.push({ time: nowIso, field: field, old: oldVal, new: newVal });
      };
      note("name", bot.name, v.name);
      if (!multi) note("symbols", [oldSymbol], [newSymbol]);
      note("timeframe", oldTf || "", newTf);
      note("wallet", bot.wallet, v.wallet);
      note("duration_days", bot.duration_days == null ? null : bot.duration_days, v.durationRaw === "" ? null : Number(v.durationRaw));
      note("loss_cap_usd", bot.loss_cap_usd == null ? null : bot.loss_cap_usd, v.capRaw === "" ? null : Number(v.capRaw));
      note("aggressiveness", bot.aggressiveness == null ? null : bot.aggressiveness, aggressiveness);
      note("drawdown_pause_pct", bot.drawdown_pause_pct == null ? null : bot.drawdown_pause_pct, agg.drawdown_pause_pct);
      note("risk_mode", bot.risk_mode || "pct", v.riskMode);
      note("risk_value", bot.risk_value, newRiskValue);
      note("leverage", bot.leverage, v.leverage);
      note("leverage_max", bot.leverage_max == null ? null : bot.leverage_max, levMax);
      note("maker_entry", !!bot.maker_entry, v.feeMode === "maker");
      note("slippage_mode", bot.slippage_mode || "none", v.slippageMode);
      bot.name = v.name;
      if (!multi) bot.symbol = newSymbol;
      bot.timeframe = newTf;
      bot.wallet = v.wallet;
      if (v.durationRaw === "") delete bot.duration_days; else bot.duration_days = Number(v.durationRaw);
      if (v.capRaw === "") delete bot.loss_cap_usd; else bot.loss_cap_usd = Number(v.capRaw);
      bot.aggressiveness = aggressiveness;
      bot.drawdown_pause_pct = agg.drawdown_pause_pct;
      bot.risk_mode = v.riskMode;
      bot.risk_value = newRiskValue;
      bot.leverage = v.leverage;
      bot.leverage_max = levMax;
      bot.maker_entry = v.feeMode === "maker";
      if (editSt) {
        var oldSt = strategyById(strategyIdForBot(bot));
        if (oldSt && oldSt.id !== editSt.id) {
          // remove rule fields that belong only to the old strategy
          var keepNames = {};
          (editSt.settings || []).forEach(function (x) { keepNames[x.name] = true; if (x.alias) keepNames[x.alias] = true; });
          (oldSt.settings || []).forEach(function (x) {
            if (!keepNames[x.name]) delete bot[x.name];
            if (x.alias && !keepNames[x.alias]) delete bot[x.alias];
          });
        }
        bot.strategy_id = editSt.id;
        bot.strategy = editEngine;
        if (editEngine === "daytrade") bot.profile = "crypto-daytrade";
        else if (editEngine === "orb") bot.profile = "forex-orb";
        else if (bot.profile === "crypto-daytrade" || bot.profile === "forex-orb" || bot.profile === "crypto-daytrade-median") bot.profile = bot.market;
        Object.keys(editSettings).forEach(function (k) { bot[k] = editSettings[k]; });
      }
      if (v.slippageMode === "none") delete bot.slippage_mode; else bot.slippage_mode = v.slippageMode;
      var oldTuneSummary = bot.auto_tune && bot.auto_tune.summary ? bot.auto_tune.summary : null;
      if (fmtChangeVal(oldTuneSummary) !== fmtChangeVal(outcome.summary)) {
        changes.push({ time: nowIso, field: "auto_tune", old: oldTuneSummary, new: outcome.summary });
      }
      bot.auto_tune = tuneRecordEdit(bot.auto_tune, outcome, nowIso);
      return writeRegistry(r.doc, r.sha, "bot: edit settings for " + bid + " from dashboard").then(function () {
        return { bot: bot, changes: changes, outcome: outcome };
      });
    }).then(function (res) {
      var bot = res.bot;
      var local = (lastData.bots || []).filter(function (x) { return x.id === bid; })[0];
      if (local) {
        local.name = bot.name;
        local.wallet = bot.wallet;
        if (!multi) local.symbols = [bot.symbol];
        local.timeframe = newTf;
        local.duration_days = bot.duration_days == null ? null : Number(bot.duration_days);
        local.loss_cap_usd = bot.loss_cap_usd == null ? null : Number(bot.loss_cap_usd);
        local.aggressiveness = bot.aggressiveness; local.drawdown_pause_pct = bot.drawdown_pause_pct;
        local.risk_mode = bot.risk_mode; local.risk_value = bot.risk_value;
        local.leverage = bot.leverage; local.leverage_max = bot.leverage_max; local.maker_entry = !!bot.maker_entry;
        local.slippage_mode = bot.slippage_mode || "none";
        local.auto_tune = bot.auto_tune;
        local.strategy = bot.strategy;
        local.strategy_id = bot.strategy_id;
        local.profile = bot.profile;
        local.settings = local.settings || {};
        local.settings.timeframe = newTf;
        local.settings.leverage = bot.leverage;
        local.settings.risk_mode = bot.risk_mode; local.settings.risk_value = bot.risk_value;
        local.settings.aggressiveness = bot.aggressiveness; local.settings.drawdown_pause_pct = bot.drawdown_pause_pct;
        local.settings.maker_entry = !!bot.maker_entry; local.settings.slippage_mode = local.slippage_mode;
        local.settings.auto_tune = bot.auto_tune;
        local.recent_changes = (local.recent_changes || []).concat(res.changes).slice(-5);
      }
      var target = (symbolChanged ? newSymbol : "") + (symbolChanged && tfChanged ? " on " : "") + (tfChanged ? tfShort(newTf) : "");
      var msg = "Saved. The next check uses the new values.";
      if ((symbolChanged || tfChanged) && openPairs.length) {
        msg = "Saved. The open trade in " + openPairs.join(", ") + " will close at market at the next check with the normal fees and slippage, then the bot switches to " + target + ".";
      } else if (symbolChanged || tfChanged) {
        msg = "Saved. The next check switches the bot to " + target + ". No trade is open.";
      }
      if (res.outcome && res.outcome.summary) msg += " " + res.outcome.summary;
      tuningEdit = false;
      if (saveBtn) { saveBtn.disabled = false; saveBtn.textContent = "Save changes"; }
      currentBotId = null;
      if (lastData && local) renderBot(lastData, bid);
      setText("bot-edit-result", msg, false);
    }).catch(function (e) {
      setText("bot-edit-result", "Could not save: " + (e && e.message ? e.message : "unknown error"), true);
    }).then(function () {
      tuningEdit = false;
      if (saveBtn) { saveBtn.disabled = false; saveBtn.textContent = "Save changes"; }
    });
  }
  function openDeleteConfirm() {
    if (!currentBotId || !lastData) return;
    var b = (lastData.bots || []).filter(function (x) { return x.id === currentBotId; })[0];
    if (!b) return;
    var open = (b.open_positions || []).map(function (p) { return p.pair; });
    var warn = $("bot-delete-warn");
    if (warn) warn.textContent = "Delete " + b.name + "? It is removed from data/bots.json, the dashboard and the MCP list. Its state, trade record, log and news (" +
      (open.length ? "including the open trade record in " + open.join(", ") + " " : "") +
      "move to data/deleted/" + b.id + "-<timestamp>/ and are kept. Restore by hand from that folder if you change your mind.";
    var box = $("bot-delete-confirm");
    if (box) box.className = "";
  }
  function closeDeleteConfirm() {
    var box = $("bot-delete-confirm"); if (box) box.className = "hidden";
    setText("bot-delete-result", "", false);
  }
  function deleteBotNow() {
    if (!currentBotId || !lastData) return;
    var bid = currentBotId;
    var b = (lastData.bots || []).filter(function (x) { return x.id === bid; })[0];
    if (!b) return;
    var stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
    var archive = "data/deleted/" + bid + "-" + stamp;
    setText("bot-delete-result", "Archiving and deleting...", false);
    $("bot-delete-btn").disabled = true; $("bot-delete-confirm-btn").disabled = true;
    var archived = [];
    readRegistry().then(function (r) {
      var keep = (r.doc.bots || []).filter(function (x) { return x.id !== bid; });
      if (keep.length === (r.doc.bots || []).length) throw new Error("bot not found in data/bots.json");
      if (!keep.length) throw new Error("Cannot delete the last bot: data/bots.json must keep at least one bot.");
      return ghListDir("data/bots/" + bid).then(function (entries) {
        var files = entries.filter(function (e) { return e && e.type === "file" && e.name; });
        var seq = Promise.resolve();
        files.forEach(function (f) {
          seq = seq.then(function () {
            return ghGetFile("data/bots/" + bid + "/" + f.name).then(function (got) {
              if (!got) return null;
              return ghPutFile(archive + "/" + f.name, got.text, "bot: archive " + bid + " " + f.name + " before delete").then(function () { archived.push(f.name); });
            });
          });
        });
        return seq.then(function () {
          var open = b.open_positions || [];
          return ghPutFile(archive + "/open_positions.json", JSON.stringify(open, null, 2) + "\n", "bot: archive open trades for " + bid)
            .then(function () { archived.push("open_positions.json"); });
        }).then(function () {
          return ghPutFile(archive + "/deleted.json", JSON.stringify({ bot_id: bid, name: b.name, deleted_at: stamp, archived_files: archived, removed_from_registry: true }, null, 2) + "\n", "bot: archive delete note for " + bid)
            .then(function () { archived.push("deleted.json"); });
        }).then(function () { return files; });
      }).then(function (files) {
        r.doc.bots = keep;
        return writeRegistry(r.doc, r.sha, "bot: delete " + bid + " from dashboard").then(function () {
          return { files: files };
        });
      });
    }).then(function (ctx) {
      var seq = Promise.resolve();
      (ctx.files || []).forEach(function (f) {
        seq = seq.then(function () {
          return ghDeleteFile("data/bots/" + bid + "/" + f.name, f.sha, "bot: remove " + bid + " files after archive").catch(function () {});
        });
      });
      return seq;
    }).then(function () {
      markDeleted(bid);
      if (lastData) {
        lastData.bots = (lastData.bots || []).filter(function (x) { return x.id !== bid; });
        lastData.scorecards = (lastData.scorecards || []).filter(function (x) { return x.id !== bid; });
        if (lastData.total && lastData.total.bots != null) lastData.total.bots = Math.max(0, lastData.bots.length);
      }
      currentBotId = null;
      location.hash = "#/";
      if (lastData) renderHome(lastData);
      var msg = "Deleted " + b.name + ". Removed from data/bots.json. Archived to " + archive + "/ (kept for restore by hand).";
      var homeRes = $("home-result");
      if (homeRes) { homeRes.textContent = msg; homeRes.className = "refresh-result small"; }
      setText("token-result", "Deleted " + b.name + " and archived it to " + archive + "/.", false);
      // Re-fetch the list now. The deleted bot stays filtered out until a newer
      // dashboard tick lands; the tick stays the long-term source.
      load();
    }).catch(function (e) {
      $("bot-delete-btn").disabled = false; $("bot-delete-confirm-btn").disabled = false;
      setText("bot-delete-result", "Could not delete: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }
  function restartBot() {
    if (!currentBotId) return;
    var bid = currentBotId;
    setText("bot-edit-result", "Requesting restart...", false);
    readRegistry().then(function (r) {
      var bot = null;
      (r.doc.bots || []).forEach(function (b) { if (b.id === bid) bot = b; });
      if (!bot) throw new Error("bot not found in data/bots.json");
      bot.enabled = true;
      bot.restart_token = new Date().toISOString() + "-" + Math.floor(Math.random() * 1e6);
      return writeRegistry(r.doc, r.sha, "bot: restart " + bid + " from dashboard");
    }).then(function () {
      setText("bot-edit-result", "Restart requested. The next check starts a fresh run: fresh loss cap and duration from current equity. The record and equity history are kept.", false);
    }).catch(function (e) {
      setText("bot-edit-result", "Could not restart: " + (e && e.message ? e.message : "unknown error"), true);
    });
  }
  function ghTestCall(url, token, method, body) {
    var headers = { "Accept": "application/vnd.github+json", "Authorization": "Bearer " + token };
    var opts = { method: method || "GET", cache: "no-store", headers: headers };
    if (body !== undefined) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    return fetch(url, opts).then(function (res) {
      return res.text().then(function (txt) {
        var j = null;
        try { j = txt ? JSON.parse(txt) : null; } catch (e) {}
        return { ok: res.ok, status: res.status, data: j };
      });
    }).catch(function (e) {
      return { ok: false, status: 0, data: null, netError: (e && e.message) ? e.message : "network error" };
    });
  }
  function ghTestFailure(label, r) {
    if (!r.status) return label + " failed: " + (r.netError || "network error") + ".";
    var msg = r.data && r.data.message ? String(r.data.message) : "";
    return label + " failed: HTTP " + r.status + (msg ? " (" + msg + ")" : "") + ".";
  }
  function ghHttpOnly(r) {
    if (!r.status) return r.netError || "network error";
    var msg = r.data && r.data.message ? String(r.data.message) : "";
    return "HTTP " + r.status + (msg ? " (" + msg + ")" : "");
  }
  function ghProbeWrite(tok, repoApi, parts) {
    var branch = "token-check-" + Date.now();
    var refUrl = repoApi + "/git/refs/heads/" + branch;
    return ghTestCall(repoApi + "/git/ref/heads/main", tok).then(function (head) {
      var sha = head.ok && head.data && head.data.object ? head.data.object.sha : "";
      if (!sha) {
        parts.push("Write test: no. Could not read main head: " + ghHttpOnly(head) + ".");
        return false;
      }
      return ghTestCall(repoApi + "/git/refs", tok, "POST", { ref: "refs/heads/" + branch, sha: sha }).then(function (made) {
        if (!made.ok) {
          parts.push("Write test: no. " + ghHttpOnly(made) + ".");
          return false;
        }
        return ghTestCall(refUrl, tok, "DELETE").then(function (del) {
          parts.push("Write test: yes.");
          if (!del.ok) parts.push("Temp branch cleanup failed: " + ghHttpOnly(del) + ".");
          return true;
        });
      });
    });
  }
  function testTokenNow() {
    var tok = getToken();
    if (!tok) {
      setText("token-test-result", "No token saved in this browser. Tap Save token first, then Test token.", true);
      return;
    }
    var repoApi = "https://api.github.com/repos/" + GH_REPO;
    setText("token-test-result", "Checking token...", false);
    Promise.all([
      ghTestCall("https://api.github.com/user", tok),
      ghTestCall(repoApi, tok)
    ]).then(function (r) {
      var user = r[0], repo = r[1];
      var parts = [];
      if (user.ok && user.data && user.data.login) parts.push("Account: " + user.data.login + ".");
      else parts.push(ghTestFailure("Account check", user));
      if (!(repo.ok && repo.data)) {
        parts.push(ghTestFailure("Repo check", repo));
        setText("token-test-result", parts.join(" "), true);
        return;
      }
      parts.push("Repo visible: yes.");
      return ghProbeWrite(tok, repoApi, parts).then(function (ok) {
        setText("token-test-result", parts.join(" "), !ok || parts.join(" ").indexOf("failed") !== -1);
      });
    });
  }
  function initControl() {
    var tokEl = $("gh-token");
    if (tokEl) tokEl.value = getToken();
    if ($("save-token")) $("save-token").addEventListener("click", function () {
      var v = ($("gh-token").value || "").trim();
      if (!saveTokenValue(v)) {
        setText("token-result", "This browser refused to store the token. Allow site data for this page, then save again.", true);
        return;
      }
      setText("token-result", v ? "Token saved in this browser only." : "No token saved.", false);
    });
    if ($("test-token")) $("test-token").addEventListener("click", testTokenNow);
    if ($("clear-token")) $("clear-token").addEventListener("click", function () {
      if (!saveTokenValue("")) {
        setText("token-result", "This browser refused to clear the token. It may still be stored.", true);
        return;
      }
      if ($("gh-token")) $("gh-token").value = "";
      setText("token-result", "Token cleared from this browser.", false);
    });
    if ($("new-aggressiveness")) $("new-aggressiveness").addEventListener("change", function () { applyCreateAggressiveness(); });
    if ($("bot-edit-aggressiveness")) $("bot-edit-aggressiveness").addEventListener("change", function () {
      if (!lastData || !currentBotId) return;
      editAggTouched = true;
      var bot = (lastData.bots || []).filter(function (x) { return x.id === currentBotId; })[0];
      applyEditAggressiveness(bot);
      ["bot-edit-risk-mode", "bot-edit-risk-value", "bot-edit-leverage"].forEach(function (id) {
        var el = $(id); if (el) el.dataset.dirty = "1";
      });
    });
    if ($("new-market")) $("new-market").addEventListener("change", function () { fillCreateOptions(false); });
    if ($("new-symbol")) $("new-symbol").addEventListener("change", function () { fillCreateOptions(true); });
    if ($("new-timeframe")) $("new-timeframe").addEventListener("change", function () { fillCreateOptions(true); });
    if ($("new-strategy")) $("new-strategy").addEventListener("change", function () {
      var st = strategyById($("new-strategy").value);
      var statusEl = $("new-strategy-status");
      if (statusEl) statusEl.textContent = strategyStatusText(st);
      renderStrategyFields($("new-strategy-settings"), st, {}, "new-rule-");
      var note = $("new-asset-note");
      if (note && st) note.textContent = marketName(readRaw("new-market")) + " \u00b7 " + readRaw("new-symbol") + " \u00b7 " + tfShort(readRaw("new-timeframe")) + " \u00b7 " + st.name;
    });
    if ($("bot-edit-strategy")) $("bot-edit-strategy").addEventListener("change", function () {
      if (!lastData || !currentBotId) return;
      var bot = (lastData.bots || []).filter(function (x) { return x.id === currentBotId; })[0];
      if (bot) renderEditStrategy(bot, false);
    });
    loadStrategyLib();
    if ($("create-bot-btn")) $("create-bot-btn").addEventListener("click", createBotFromForm);
    if ($("pool-save")) $("pool-save").addEventListener("click", savePoolSlices);
    if ($("portfolio-save")) $("portfolio-save").addEventListener("click", savePortfolioLimits);
    if ($("portfolio-reset-kill")) $("portfolio-reset-kill").addEventListener("click", resetPoolKillSwitch);
    if ($("dash-run-backtest")) $("dash-run-backtest").addEventListener("click", function () {
      var sel = $("dash-tool-bot"); runServerTool(sel ? sel.value : "", "backtest", "dash-tool-result");
    });
    if ($("dash-run-check")) $("dash-run-check").addEventListener("click", function () {
      var sel = $("dash-tool-bot"); runServerTool(sel ? sel.value : "", "check", "dash-tool-result");
    });
    if ($("bot-run-backtest")) $("bot-run-backtest").addEventListener("click", function () {
      runServerTool(currentBotId, "backtest", "bot-tool-result");
    });
    if ($("bot-run-check")) $("bot-run-check").addEventListener("click", function () {
      runServerTool(currentBotId, "check", "bot-tool-result");
    });
    if ($("bot-save-settings")) $("bot-save-settings").addEventListener("click", saveBotSettings);
    if ($("bot-restart")) $("bot-restart").addEventListener("click", restartBot);
    if ($("bot-delete-btn")) $("bot-delete-btn").addEventListener("click", openDeleteConfirm);
    if ($("bot-delete-confirm-btn")) $("bot-delete-confirm-btn").addEventListener("click", deleteBotNow);
    if ($("bot-delete-cancel-btn")) $("bot-delete-cancel-btn").addEventListener("click", closeDeleteConfirm);
    ["bot-edit-name", "bot-edit-symbol", "bot-edit-timeframe", "bot-edit-wallet", "bot-edit-duration",
     "bot-edit-cap", "bot-edit-aggressiveness", "bot-edit-risk-mode", "bot-edit-risk-value", "bot-edit-leverage",
     "bot-edit-fee-mode", "bot-edit-slippage-mode", "bot-edit-strategy"].forEach(function (id) {
      var el = $(id);
      if (el) el.addEventListener("input", function () { el.dataset.dirty = "1"; });
      if (el) el.addEventListener("change", function () { el.dataset.dirty = "1"; });
    });
    if ($("save-profile-btn")) $("save-profile-btn").addEventListener("click", saveProfileFromForm);
    if ($("update-profile-btn")) $("update-profile-btn").addEventListener("click", updateProfileFromForm);
    if ($("delete-profile-btn")) $("delete-profile-btn").addEventListener("click", deleteProfileFromForm);
    if ($("profile-edit-id")) $("profile-edit-id").addEventListener("change", fillProfileEditFields);
    if ($("new-profile-select")) $("new-profile-select").addEventListener("change", function () {
      var p = savedProfileById($("new-profile-select").value);
      if (p) applyProfileToCreate(p);
    });
    document.addEventListener("click", function (ev) {
      var t = ev.target && ev.target.closest ? ev.target.closest("[data-profile-use],[data-profile-edit],[data-profile-delete],[data-profile-delete-confirm],[data-profile-delete-cancel]") : null;
      if (!t) return;
      var useId = t.getAttribute("data-profile-use");
      if (useId) {
        var pu = savedProfileById(useId);
        if (pu) {
          if ($("new-profile-select")) $("new-profile-select").value = useId;
          applyProfileToCreate(pu);
          location.hash = "#/create";
        }
        return;
      }
      var delId = t.getAttribute("data-profile-delete");
      if (delId) {
        var row = t.closest ? t.closest(".profile-row") : null;
        var confirmBox = row ? row.querySelector("[data-confirm-for]") : null;
        if (confirmBox) confirmBox.classList.toggle("hidden");
        return;
      }
      var confirmId = t.getAttribute("data-profile-delete-confirm");
      if (confirmId) {
        deleteProfileById(confirmId);
        return;
      }
      var cancelId = t.getAttribute("data-profile-delete-cancel");
      if (cancelId) {
        var row2 = t.closest ? t.closest(".profile-row") : null;
        var box2 = row2 ? row2.querySelector("[data-confirm-for]") : null;
        if (box2) box2.classList.add("hidden");
        return;
      }
      var editId = t.getAttribute("data-profile-edit");
      if (editId) {
        if ($("profile-edit-id")) $("profile-edit-id").value = editId;
        fillProfileEditFields();
        var sec = $("saved-profiles-card");
        if (sec) sec.open = true;
        var det = sec ? sec.querySelector("details") : null;
        if (det) det.open = true;
        if (sec && sec.scrollIntoView) sec.scrollIntoView({ block: "start" });
      }
    });
    fillCreateOptions(false);
    applyCreateAggressiveness();
  }

  var previousView = null;
  var previousBotId = null;

  function openSheet(html) {
    var s = $("sheet");
    if (!s) return;
    if ($("sheet-body")) $("sheet-body").innerHTML = html;
    s.className = "sheet-backdrop";
  }
  function closeSheet() {
    var s = $("sheet");
    if (s) s.className = "sheet-backdrop hidden";
  }
  function menuHtml() {
    return '<div class="sheet-title">Menu</div>' +
      '<a class="sheet-item" href="#/score">Scorecard</a>' +
      '<a class="sheet-item" href="#/feed">Trade feed</a>' +
      '<a class="sheet-item" href="#/create">Create bot</a>' +
      '<a class="sheet-item" href="#/settings">Settings</a>' +
      '<a class="sheet-item" href="#/help">Help and rules</a>' +
      '<a class="sheet-item" href="backtest.html">Backtest page</a>' +
      '<button class="sheet-item" type="button" data-sheet-refresh="1">Refresh now</button>';
  }
  function botSwitchHtml(d, currentId) {
    var rows = (d.bots || []).map(function (b) {
      return '<a class="sheet-item' + (b.id === currentId ? " active" : "") + '" href="#/bot/' + encodeURIComponent(b.id) + '">' +
        "<span>" + esc(b.name) + "</span><small>" + esc((b.symbols || []).join(", ")) + ' \u00b7 <span class="' + tone(b.pnl) + '">' + pct(b.pnl_pct) + "</span></small></a>";
    }).join("");
    return '<div class="sheet-title">Bots</div>' + rows + '<a class="sheet-item" href="#/create">+ Create bot</a>';
  }
  function setBotTab(name) {
    document.querySelectorAll(".subtab").forEach(function (btn) {
      btn.classList.toggle("active", btn.getAttribute("data-btab") === name);
    });
    document.querySelectorAll(".btab").forEach(function (p) {
      p.classList.toggle("hidden", p.getAttribute("data-bpanel") !== name);
    });
  }
  function redrawChart(key) {
    var a = chartArgs[key];
    if (!a) return;
    chart(a.box, a.startLabel, a.endLabel, a.curve, a.base, key);
  }
  function initShell() {
    if ($("home-bots")) $("home-bots").addEventListener("click", function (e) {
      var t = e.target.closest ? e.target.closest("[data-home-bot]") : null;
      if (!t) return;
      e.preventDefault();
      homeBotId = t.getAttribute("data-home-bot");
      writeHomeBot(homeBotId);
      if (lastData) {
        var b = renderHomeSelected(lastData);
        renderHomeBotList(lastData, b);
      }
    });
    if ($("menu-btn")) $("menu-btn").addEventListener("click", function () { openSheet(menuHtml()); });
    var sheet = $("sheet");
    if (sheet) {
      sheet.addEventListener("click", function (e) {
        if (e.target === sheet) { closeSheet(); return; }
        var t = e.target.closest ? e.target.closest("[data-sheet-refresh]") : null;
        if (t) { closeSheet(); refreshNow(); return; }
        var a = e.target.closest ? e.target.closest("a") : null;
        if (a) closeSheet();
      });
    }
    if ($("bot-switch")) $("bot-switch").addEventListener("click", function () {
      if (lastData && currentBotId) openSheet(botSwitchHtml(lastData, currentBotId));
    });
    document.querySelectorAll(".subtab").forEach(function (btn) {
      btn.addEventListener("click", function () { setBotTab(btn.getAttribute("data-btab")); });
    });
    document.querySelectorAll(".range-row .range-chip").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var row = btn.parentNode, key = row.getAttribute("data-chart");
        if (key === "asset") {
          assetState.range = btn.getAttribute("data-range");
          row.querySelectorAll(".range-chip").forEach(function (b2) { b2.classList.toggle("active", b2 === btn); });
          resetRulerMeasurement();
          redrawAsset();
          return;
        }
        var st = chartState[key] || (chartState[key] = { range: "All", fill: true, includeBase: false });
        st.range = btn.getAttribute("data-range");
        row.querySelectorAll(".range-chip").forEach(function (b2) { b2.classList.toggle("active", b2 === btn); });
        redrawChart(key);
      });
    });
    if ($("asset-live-selector")) $("asset-live-selector").addEventListener("click", function () {
      assetState.range = "Live";
      document.querySelectorAll(".asset-ranges .range-chip").forEach(function (b2) {
        b2.classList.toggle("active", b2.getAttribute("data-range") === "Live");
      });
      resetRulerMeasurement();
      redrawAsset();
    });
    document.querySelectorAll(".asset-modes .mode-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (btn.classList.contains("hidden")) return;
        assetState.mode = btn.getAttribute("data-asset-mode") === "candles" ? "candles" : "line";
        resetRulerMeasurement();
        redrawAsset();
      });
    });
    if ($("asset-ruler-toggle")) {
      $("asset-ruler-toggle").addEventListener("click", function () {
        var btn = $("asset-ruler-toggle");
        assetRuler.active = !assetRuler.active;
        assetRuler.dragging = false;
        assetRuler.start = null;
        assetRuler.end = null;
        btn.classList.toggle("active", assetRuler.active);
        btn.setAttribute("aria-pressed", assetRuler.active ? "true" : "false");
        var wrap = $("asset-chart-wrap");
        if (wrap) wrap.classList.toggle("ruler-on", assetRuler.active);
        var ro = $("asset-ruler-readout");
        if (ro) ro.textContent = assetRuler.active ? "Drag A to B on our chart to measure." : "Tap Ruler, then drag A to B on our chart.";
        drawRulerOverlay();
      });
    }
    var assetChartBox = $("asset-chart");
    if (assetChartBox) {
      assetChartBox.addEventListener("pointerdown", function (ev) {
        if (!assetRuler.active || !assetPlot) return;
        var pt = rulerPointFromEvent(ev);
        if (!pt) return;
        ev.preventDefault();
        if (assetChartBox.setPointerCapture) { try { assetChartBox.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ } }
        assetRuler.dragging = true;
        assetRuler.start = pt;
        assetRuler.end = pt;
        rulerReadout(pt, pt);
        drawRulerOverlay();
      });
      assetChartBox.addEventListener("pointermove", function (ev) {
        if (!assetRuler.dragging) return;
        var pt = rulerPointFromEvent(ev);
        if (!pt) return;
        ev.preventDefault();
        assetRuler.end = pt;
        rulerReadout(assetRuler.start, pt);
        drawRulerOverlay();
      });
      var endRulerDrag = function (ev) {
        if (!assetRuler.dragging) return;
        var pt = rulerPointFromEvent(ev);
        if (pt) assetRuler.end = pt;
        assetRuler.dragging = false;
        if (assetRuler.start && assetRuler.end) rulerReadout(assetRuler.start, assetRuler.end);
        drawRulerOverlay();
      };
      assetChartBox.addEventListener("pointerup", endRulerDrag);
      assetChartBox.addEventListener("pointercancel", endRulerDrag);
    }
    if ($("asset-marks-toggle")) {
      $("asset-marks-toggle").addEventListener("change", function () {
        assetState.showMarks = !!$("asset-marks-toggle").checked;
        redrawAsset();
      });
    }
    if ($("tv-expand")) {
      $("tv-expand").addEventListener("click", function () {
        var card = $("tv-chart-card");
        if (!card) return;
        var on = !card.classList.contains("expanded");
        card.classList.toggle("expanded", on);
        var btn = $("tv-expand");
        btn.textContent = on ? "Close full screen" : "Expand";
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      });
    }
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") collapseTvCard();
    });
    document.querySelectorAll(".chart-modes .mode-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var key = btn.getAttribute("data-chart");
        var st = chartState[key] || (chartState[key] = { range: "All", fill: true, includeBase: false });
        var mode = btn.getAttribute("data-mode");
        if (mode === "fill") st.fill = !st.fill;
        else if (mode === "scale") st.includeBase = !st.includeBase;
        document.querySelectorAll('.chart-modes .mode-btn[data-chart="' + key + '"]').forEach(function (b2) {
          var m = b2.getAttribute("data-mode");
          b2.classList.toggle("active", m === "fill" ? st.fill : st.includeBase);
        });
        redrawChart(key);
      });
    });
  }

  function route() {
    var hash = location.hash || "#/";
    var m = hash.match(/^#\/bot\/([^\/]+)(?:\/([a-z-]+))?$/);
    var mm = hash.match(/^#\/more\/(.+)$/);
    var view = "home";
    var bid = null;
    var tab = "positions";
    if (m) { view = "bot"; bid = decodeURIComponent(m[1]); tab = m[2] || "positions"; }
    else if (mm) { view = "more"; bid = decodeURIComponent(mm[1]); }
    else if (hash.indexOf("#/hunt") === 0) view = "hunt";
    else if (hash.indexOf("#/exposure") === 0) view = "exposure";
    else if (hash.indexOf("#/control") === 0) view = "control";
    else if (hash.indexOf("#/score") === 0) view = "score";
    else if (hash.indexOf("#/activity") === 0 || hash.indexOf("#/feed") === 0) view = "activity";
    else if (hash.indexOf("#/create") === 0) view = "create";
    else if (hash.indexOf("#/settings") === 0) view = "settings";
    else if (hash.indexOf("#/help") === 0) view = "help";
    var pages = { home: "home", bot: "botpage", more: "morepage", exposure: "exposurepage", hunt: "huntpage", control: "controlpage", score: "scorepage", activity: "activitypage", create: "createpage", settings: "settingspage", help: "helppage" };
    Object.keys(pages).forEach(function (k) {
      var el = $(pages[k]);
      if (el) el.className = k === view ? "view" : "view hidden";
    });
    var navKey = (view === "bot" || view === "more" || view === "hunt" || view === "control" || view === "exposure") ? "home" : view;
    document.querySelectorAll("[data-nav]").forEach(function (el) {
      el.classList.toggle("active", el.getAttribute("data-nav") === navKey);
    });
    if (lastData) {
      if (view === "bot") {
        renderBot(lastData, bid);
        var btn = document.querySelector('.subtab[data-btab="' + tab + '"]');
        if (!btn) tab = "positions";
        setBotTab(tab);
        if (tab === "brain" && $("bot-brain-card")) $("bot-brain-card").scrollIntoView({ block: "start" });
        if (tab === "backtest") {
          setBotTab("manage");
          if ($("bot-tools-card")) $("bot-tools-card").scrollIntoView({ block: "start" });
        }
      }
      else if (view === "home") renderHome(lastData);
      else if (view === "more") renderMore(lastData, bid);
      else if (view === "exposure") renderExposure(lastData);
      else if (view === "hunt") { if (lastHunt) renderHunt(lastHunt); else loadHunt(); }
      else if (view === "control") renderTotals(lastData);
      else if (view === "activity") renderActivity(lastData);
      else if (view === "score") scorecardSummary(lastData);
    }
    if (view !== "bot") collapseTvCard();
    if (view !== previousView || (m && bid !== previousBotId)) window.scrollTo(0, 0);
    previousView = view;
    previousBotId = bid;
  }

  // Deleted bots stay gone on this browser until the dashboard data catches up
  // with the next tick: remember id -> delete time (seconds) locally, filter
  // the bot out of loaded data, and clear the marker once a newer check lands.
  var DELETED_KEY = "paperbot_deleted_ids";
  function readDeletedIds() {
    try { return JSON.parse(localStorage.getItem(DELETED_KEY) || "{}") || {}; } catch (e) { return {}; }
  }
  function writeDeletedIds(obj) {
    try { localStorage.setItem(DELETED_KEY, JSON.stringify(obj || {})); } catch (e) { /* private mode */ }
  }
  function markDeleted(botId) {
    var m = readDeletedIds();
    m[botId] = Math.floor(Date.now() / 1000);
    writeDeletedIds(m);
  }
  function filterDeletedBots(d) {
    if (!d || !Array.isArray(d.bots)) return d;
    var m = readDeletedIds();
    var ids = Object.keys(m);
    if (!ids.length) return d;
    var hb = Number(d.heartbeat_ts) || 0;
    var lc = latestCheck(d);
    if (lc && lc.ts && Number(lc.ts) > hb) hb = Number(lc.ts);
    var changed = false, drop = {};
    ids.forEach(function (id) {
      if (hb >= Number(m[id])) { delete m[id]; changed = true; return; }
      drop[id] = true;
    });
    if (changed) writeDeletedIds(m);
    if (Object.keys(drop).length) {
      d.bots = d.bots.filter(function (b) { return b && !drop[b.id]; });
      if (Array.isArray(d.scorecards)) d.scorecards = d.scorecards.filter(function (s) { return s && !drop[s.id]; });
      if (d.total && d.total.bots != null) d.total.bots = d.bots.length;
    }
    return d;
  }

  function render(d) {
    lastData = filterDeletedBots(d);
    route();
    $("updated").textContent = " Page data from " + (d.generated_at ? d.generated_at.replace("T", " ").replace("Z", " UTC") : "unknown") + ".";
    $("rules").textContent = "Each bot has its own wallet, state, log and rules profile. " + (d.global_paused ? "Global kill switch is ON." : "Global kill switch is off.");
  }

  function fail(message) {
    var stale = $("stale");
    stale.className = "banner warn";
    stale.innerHTML = "Could not load the dashboard data." + '<span class="banner-sub">' + esc(message) + "</span>";
    $("status-line").textContent = "Data unavailable";
    $("dot").className = "dot bad";
  }

  // Refresh now: ask the GitHub API for the newest committed dashboard file
  // with the cache bypassed, so the phone does not show an old GitHub Pages
  // copy. If the API call fails it falls back to the page file, also uncached.
  var FRESH_URL = "https://api.github.com/repos/mkuhtze-code/kraken-paper-bot/contents/docs/data/dashboard.json?ref=main&t=";
  var CHECKING_TEXT = "Checking...";

  function resultEls() { return [$("refresh-result"), $("bot-refresh-result")]; }
  function setResult(text, isError) {
    resultEls().forEach(function (el) {
      if (!el) return;
      el.textContent = text || "";
      el.className = "refresh-result small" + (isError ? " bad" : "");
    });
  }
  function checkTs(d) {
    var lc = latestCheck(d);
    return lc && lc.ts ? lc.ts : null;
  }
  function dataTimeText(d) {
    if (d && d.generated_at) {
      return "Data time: " + d.generated_at.replace("T", " ").replace("Z", " UTC") + ".";
    }
    return "Data time unknown.";
  }
  function fetchJson(url, opts, timeoutMs) {
    var ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    var timer = null;
    var options = opts || {};
    if (ctrl && timeoutMs) {
      timer = setTimeout(function () { ctrl.abort(); }, timeoutMs);
      options.signal = ctrl.signal;
    }
    return fetch(url, options).then(function (res) {
      if (!res.ok) throw new Error("HTTP " + res.status);
      return res.json();
    }).then(function (data) {
      if (timer) clearTimeout(timer);
      return data;
    }, function (err) {
      if (timer) clearTimeout(timer);
      throw err;
    });
  }
  function fetchFresh() {
    return fetchJson(FRESH_URL + Date.now(), {
      cache: "no-store",
      headers: { "Accept": "application/vnd.github.raw+json" }
    }, 15000).catch(function (apiErr) {
      return fetchJson(DATA_URL + "?t=" + Date.now(), { cache: "no-store" }, 15000)
        .then(function (d) { d.__fallback = true; return d; })
        .catch(function () { throw apiErr; });
    });
  }
  function refreshNow() {
    var btns = [$("refresh"), $("bot-refresh")];
    var before = lastData ? checkTs(lastData) : null;
    var labels = btns.map(function (b) { return b ? b.textContent : ""; });
    btns.forEach(function (b) { if (b) { b.disabled = true; b.textContent = CHECKING_TEXT; } });
    setResult(CHECKING_TEXT + " Fetching the newest data from GitHub...", false);
    fetchFresh().then(function (d) {
      render(d);
      loadHunt();
      var after = checkTs(d);
      var hh = after ? hhmm(after) : "\u2014";
      var msg;
      if (before != null && after != null && after <= before) {
        msg = "No new check since " + hh + " (" + ago(after) + "). " + dataTimeText(d);
      } else if (after != null) {
        msg = "New check: last check " + hh + " (" + ago(after) + "). " + dataTimeText(d);
      } else {
        msg = "No check time in the data yet. " + dataTimeText(d);
      }
      if (d.__fallback) msg += " GitHub API was not reachable; used the page data file.";
      setResult(msg, false);
    }).catch(function (err) {
      setResult("Could not get fresh data (" + (err && err.message ? err.message : "network error") +
        "). The old data is still on the page. " + dataTimeText(lastData), true);
    }).then(function () {
      btns.forEach(function (b, i) { if (b) { b.disabled = false; b.textContent = labels[i] || "Refresh now"; } });
    });
  }
  function load() {
    fetch(DATA_URL + "?t=" + Date.now(), { cache: "no-store" })
      .then(function (res) { if (!res.ok) throw new Error("HTTP " + res.status); return res.json(); })
      .then(render)
      .catch(function (err) { fail(err && err.message ? err.message : "network error"); });
    loadHunt();
  }

  $("refresh").addEventListener("click", refreshNow);
  $("bot-refresh").addEventListener("click", refreshNow);
  initManual();
  window.addEventListener("hashchange", function () { closeSheet(); route(); });
  initControl();
  initShell();
  load();
  setInterval(load, 60000);
  setInterval(function () { if (lastData) route(); }, 15000);
})();
