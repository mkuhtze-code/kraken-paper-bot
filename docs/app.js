/* Phone dashboard for the paper-trading bot platform. Read-only: it only fetches JSON. */
(function () {
  "use strict";

  var DATA_URL = "data/dashboard.json";
  var $ = function (id) { return document.getElementById(id); };
  var ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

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
    var maker = st.maker_fee_pct == null ? 0.10 : st.maker_fee_pct;
    var taker = st.taker_fee_pct == null ? 0.10 : st.taker_fee_pct;
    var slipBps = st.slippage_bps == null ? 1.55 : st.slippage_bps;
    return "Fee model: " + Number(maker).toFixed(2) + "% maker / " + Number(taker).toFixed(2) + "% taker. " +
      "Source: " + (b.fee_source || st.fee_source || "Binance / Bybit spot Regular User 0.10% maker / 0.10% taker (docs/DAILY_PROFIT_FEASIBILITY.md)") +
      ". Slippage: " + Number(slipBps).toFixed(2) + " bps per fill. Source: " +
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
    return "Last gap: " + shortTime(g.start) + " to " + shortTime(g.end) + " (" + len + ")";
  }
  function botStateLabel(b) {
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
    var text = on + " of " + bots.length + " ON";
    if (paused) text += ", " + paused + " paused";
    if (stopped) text += ", " + stopped + " stopped";
    if (off) text += ", " + off + " off";
    return text + (d.global_paused ? " \u00b7 global pause ON" : " \u00b7 not paused");
  }
  function botStateText(b) {
    var label = botStateLabel(b);
    if (b.stopped) return label + (b.stop_reason ? " \u00b7 " + b.stop_reason : "");
    if (!b.enabled) return label + " (switched off)";
    if (b.paused) return label;
    return label + " \u00b7 not paused";
  }

  function gradeClass(g) {
    if (g === "strong") return "grade grade-strong";
    if (g === "weak") return "grade grade-weak";
    if (g === "failing") return "grade grade-failing";
    return "grade grade-ok";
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
      box.innerHTML = rows.length ? '<div class="table-wrap"><table class="sc-table"><thead><tr>' +
        '<th>Grade</th><th>Bot</th><th>Return</th><th>PF</th><th>Trades</th><th>Max DD</th><th>Days no trade</th><th>Reason</th>' +
        '</tr></thead><tbody>' + rows.map(function (s) {
          return '<tr class="sc-row"><td><span class="' + gradeClass(s.grade) + '">' + esc(s.grade_label || s.grade || "\u2014") + '</span></td>' +
            '<td><a href="#/bot/' + encodeURIComponent(s.id) + '">' + esc(s.name || s.id) + '</a></td>' +
            '<td class="' + tone(s.return_pct) + '">' + pct(s.return_pct) + '</td>' +
            '<td>' + esc(pfValue(s.profit_factor_display != null ? s.profit_factor_display : s.profit_factor)) + '</td>' +
            '<td>' + esc(s.trades == null ? 0 : s.trades) + '</td>' +
            '<td>-' + Number(s.max_drawdown_pct || 0).toFixed(2) + '%</td>' +
            '<td>' + Number(s.days_without_trade || 0).toFixed(1) + '</td>' +
            '<td class="sc-reason">' + esc(s.reason || "") + '</td></tr>';
        }).join("") + '</tbody></table></div>' : '<div class="empty">No scorecards yet. They fill in on the next tick.</div>';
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
      logBox.innerHTML = logs.length ? '<div class="table-wrap"><table class="sc-table"><thead><tr><th>Time</th><th>Bot</th><th>Rule</th><th>Numbers and reason</th></tr></thead><tbody>' +
        logs.slice().reverse().map(function (p) {
          return '<tr><td class="muted small">' + esc((p.time || "").replace("T", " ").replace("Z", "")) + '</td><td>' + esc(p.bot || "") + '</td><td>' + esc(p.rule || "") + '</td>' +
            '<td class="small">' + esc(p.reason || "") + ' <span class="muted">' + esc(JSON.stringify(p.numbers || {})) + '</span></td></tr>';
        }).join("") + '</tbody></table></div>' : '<div class="muted small">No automatic pauses yet.</div>';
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
      '<div><span class="label">Win rate</span><b>' + (s.win_rate_pct == null ? "\u2014" : Number(s.win_rate_pct).toFixed(1) + "%") + '</b></div>' +
      '<div><span class="label">Closed trades</span><b>' + esc(s.trades == null ? 0 : s.trades) + '</b></div>' +
      '<div><span class="label">Trades per week</span><b>' + Number(s.trades_per_week || 0).toFixed(2) + '</b></div>' +
      '<div><span class="label">Max drawdown</span><b>-' + Number(s.max_drawdown_pct || 0).toFixed(2) + '%</b></div>' +
      '<div><span class="label">Fees paid (share of start)</span><b>' + usd(s.fees_usd) + ' (' + Number(s.fees_pct_of_start || 0).toFixed(2) + '%)</b></div>' +
      '<div><span class="label">Slippage paid (share of start)</span><b>' + usd(s.slippage_usd) + ' (' + Number(s.slippage_pct_of_start || 0).toFixed(2) + '%)</b></div>' +
      '<div><span class="label">Days without a closed trade</span><b>' + Number(s.days_without_trade || 0).toFixed(1) + '</b></div>' +
      '</div>' +
      '<p class="reason small">' + (ap.exempt ? "<b>Exempt from auto-pause:</b> this bot is part of a running pre-registered fixed test. " + esc(ap.note || "") :
        (ap.would_pause ? "<b>Auto-pause rule met:</b> " + esc(ap.reason || "") : "No auto-pause rule is met now.")) + '</p>';
  }

  function chart(box, startLabel, endLabel, curve, base) {
    if (!curve || curve.length < 2) {
      box.innerHTML = '<div class="empty" style="margin:14px 0 0">The equity chart fills in after the next few checks.</div>';
      startLabel.textContent = "\u2014"; endLabel.textContent = "\u2014";
      return;
    }
    var W = 320, H = 130, padL = 4, padR = 4, padT = 10, padB = 10;
    var values = curve.map(function (p) { return Number(p.e); });
    var lo = Math.min.apply(null, values.concat([base]));
    var hi = Math.max.apply(null, values.concat([base]));
    if (hi === lo) { hi += 1; lo -= 1; }
    var span = hi - lo;
    var x = function (i) { return padL + (W - padL - padR) * (i / (curve.length - 1)); };
    var y = function (v) { return padT + (H - padT - padB) * (1 - (v - lo) / span); };
    var pts = curve.map(function (p, i) { return x(i).toFixed(1) + "," + y(Number(p.e)).toFixed(1); });
    var last = values[values.length - 1];
    var color = last >= base ? "#3fb950" : "#ff6b61";
    var baseY = y(base).toFixed(1);
    box.innerHTML = '<svg viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" role="img" aria-label="Equity curve">' +
      '<line x1="0" x2="' + W + '" y1="' + baseY + '" y2="' + baseY + '" stroke="#3a4a5c" stroke-width="1" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>' +
      '<polyline points="' + pts.join(" ") + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>' +
      "</svg>";
    startLabel.textContent = shortTime(curve[0].t) + " \u00b7 " + usd(curve[0].e, 0);
    endLabel.textContent = shortTime(curve[curve.length - 1].t) + " \u00b7 " + usd(last, 0);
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
      sub.textContent = "Ticks every 5 to 15 minutes \u00b7 " + (lc.ok ? "last run OK" : "last run had data errors") + " \u00b7 read-only";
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

  function renderHome(d) {
    var t = d.total || {};
    document.title = "Paper Bots \u00b7 " + signedUsd(t.pnl);
    statusBlock("", d, null);
    $("total-equity").textContent = usd(t.equity);
    var pnlEl = $("total-pnl");
    pnlEl.className = "pnl " + tone(t.pnl);
    pnlEl.textContent = signedUsd(t.pnl) + " (" + pct(t.pnl_pct) + ") since start";
    var todayEl = $("total-today");
    todayEl.textContent = signedUsd(t.today_pnl) + " (" + pct(t.today_pnl_pct) + ")";
    todayEl.className = tone(t.today_pnl);
    $("total-open").textContent = t.open_positions == null ? "\u2014" : t.open_positions;
    $("total-on").textContent = (t.bots_on == null ? "\u2014" : t.bots_on) + " / " + (t.bots || 0);
    $("total-start").textContent = usd(t.starting, 0);
    $("total-fees").textContent = usd(t.fees_paid);
    $("total-trades").textContent = t.trades == null ? "\u2014" : t.trades;
    chart($("total-chart"), $("total-chart-start"), $("total-chart-end"), d.curve, t.starting);
    scorecardSummary(d);

    var box = $("bots");
    box.innerHTML = (d.bots || []).map(function (b) {
      var state = botStateLabel(b);
      var cls = b.stopped ? "stop" : (!b.enabled ? "off" : (b.paused ? "pause" : "on"));
      var lc = b.last_check;
      return '<a class="botcard" href="#/bot/' + encodeURIComponent(b.id) + '">' +
        '<div class="botcard-head"><span class="botname">' + esc(b.name) + '</span><span class="estate ' + cls + '">' + state + "</span></div>" +
        '<div class="botmeta muted small">' + esc(marketName(b.market)) + " \u00b7 " + esc((b.symbols || []).join(", ")) + " \u00b7 " + esc(tfShort(b.timeframe)) +
        " \u00b7 " + esc(Number(b.leverage || 1) + "x") + (b.strategy === "daytrade" ? " \u00b7 day trade (long/short)" : "") +
        (b.maker_entry ? " \u00b7 maker entry" : "") +
        (b.leverage_warning ? ' <span class="tag stop">' + esc(Number(b.leverage) + "x leverage") + "</span>" : "") + "</div>" +
        '<div class="botcard-nums">' +
        '<div><span class="label">Money left</span><b>' + usd(b.equity) + "</b></div>" +
        '<div><span class="label">Loss cap used of total</span><b>' + esc(capText(b)) + "</b></div>" +
        '<div><span class="label">Time left</span><b>' + esc(timeLeftText(b)) + "</b></div>" +
        "</div>" +
        '<div class="botcard-nums" style="margin-top:8px">' +
        '<div><span class="label">Since start</span><b class="' + tone(b.pnl) + '">' + pct(b.pnl_pct) + "</b></div>" +
        '<div><span class="label">Today</span><b class="' + tone(b.today_pnl) + '">' + pct(b.today_pnl_pct) + "</b></div>" +
        '<div><span class="label">Equity</span><b>' + usd(b.equity) + "</b></div>" +
        "</div>" +
        (function () {
          var s = b.scorecard || {};
          if (!s.grade) return "";
          var ap = s.auto_pause || {};
          return '<div class="scorecard-brief">' +
            '<div class="sc-head"><span class="' + gradeClass(s.grade) + '">' + esc(s.grade_label || s.grade) + '</span>' +
            '<span class="muted small">Return ' + pct(s.return_pct) + ' \u00b7 PF ' + esc(pfValue(s.profit_factor_display != null ? s.profit_factor_display : s.profit_factor)) +
            ' \u00b7 ' + esc(s.trades == null ? 0 : s.trades) + ' trades \u00b7 DD -' + Number(s.max_drawdown_pct || 0).toFixed(2) + '% \u00b7 ' + Number(s.days_without_trade || 0).toFixed(1) + 'd no trade</span></div>' +
            '<div class="sc-reason small">' + esc(s.reason || "") + (ap.exempt ? ' <span class="tag info">auto-pause exempt</span>' : "") + '</div></div>';
        })() +
        (b.stopped && b.stop_reason ? '<div class="botcard-stop">' + esc(b.stop_reason) + "</div>" : "") +
        '<div class="botcard-foot muted small">Last checked ' + ago(lc && lc.ts) + (lc && !lc.ok ? " \u00b7 data error" : "") + " \u203a</div>" +
        "</a>";
    }).join("") || '<div class="empty">No bots in data/bots.json yet.</div>';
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
    var riskSet = c.risk_mode === "usd" ? usd(c.risk_setting) + " per trade" : (Number(c.risk_setting || 0) * 100).toFixed(2) + "% of equity per trade";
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
    box.innerHTML = '<article class="pos">' + head + blame +
      '<div class="kv"><span>Entry price</span><b>' + price(c.entry, b.market) + '</b></div>' +
      '<div class="kv stop"><span>Stop price</span><b>' + price(c.stop, b.market) + '</b></div>' +
      '<div class="kv"><span>Range and stop distance</span><b>' + price(c.stop_distance, b.market) + ' (' +
      (c.stop_distance_pct == null ? "\u2014" : Number(c.stop_distance_pct).toFixed(2) + "%") + ')</b></div>' +
      '<div class="kv"><span>Money at risk</span><b>' + usd(c.risk_amount) + ' (' + Number(c.risk_pct || 0).toFixed(2) + '% of equity) \u00b7 setting: ' + riskSet + '</b></div>' +
      '<div class="kv"><span>Position size</span><b>' + qty(c.qty) + ' (' + usd(c.notional) + ')</b></div>' +
      '<div class="kv"><span>Margin used</span><b>' + usd(c.margin) + '</b></div>' +
      '<div class="kv"><span>Leverage used</span><b>' + Number(c.leverage_used || 1) + 'x (set ' + Number(c.leverage_set || 1) + 'x, ceiling ' + Number(c.leverage_max || 5) + 'x)</b></div>' +
      liqRow +
      '<div class="kv"><span>Round-trip fee</span><b>' + usd(c.round_trip_fee) + ' (' + feeMode + ')</b></div>' +
      '<div class="kv"><span>Funding (paper est.)</span><b>' + usd(c.funding_est_per_day) + ' per day at ' + Number(c.funding_rate_annual_pct || 8).toFixed(0) + '% a year on the borrowed part</b></div>' +
      '</article>';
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
    $("bot-name").textContent = b.name + " \u00b7 " + marketName(b.market) + " \u00b7 " + b.symbols.join(", ");
    $("bot-equity").textContent = usd(b.equity);
    var pnlEl = $("bot-pnl");
    pnlEl.className = "pnl " + tone(b.pnl);
    pnlEl.textContent = signedUsd(b.pnl) + " (" + pct(b.pnl_pct) + ") since start";
    var todayEl = $("bot-today");
    todayEl.textContent = signedUsd(b.today_pnl) + " (" + pct(b.today_pnl_pct) + ")";
    todayEl.className = tone(b.today_pnl);
    $("bot-cash").textContent = usd(b.cash);
    $("bot-fees").textContent = usd(b.fees_paid);
    $("bot-start").textContent = usd(b.starting_balance, 0);
    $("bot-dd").textContent = "-" + Number(b.max_drawdown_pct || 0).toFixed(2) + "%";
    if ($("bot-money-left")) $("bot-money-left").textContent = usd(b.equity);
    if ($("bot-loss-cap")) $("bot-loss-cap").textContent = capText(b) + (b.loss_cap_usd != null && !b.stopped ? " (room " + usd(b.loss_cap_remaining_usd) + ")" : "");
    if ($("bot-time-left")) $("bot-time-left").textContent = timeLeftText(b) + (b.duration_days != null && b.run_ends_at && !b.stopped ? " \u00b7 ends " + shortTime(b.run_ends_at) : "");
    var stoppedBanner = $("bot-stopped");
    if (stoppedBanner) {
      if (b.stopped) {
        stoppedBanner.className = "banner";
        stoppedBanner.innerHTML = esc(b.stop_reason || "Stopped") + '<span class="banner-sub">The bot stays stopped and keeps its record. Press Restart below to start a fresh loss cap and duration.</span>';
      } else { stoppedBanner.className = "banner hidden"; stoppedBanner.textContent = ""; }
    }
    var stoppedReason = $("bot-stopped-reason");
    if (stoppedReason) stoppedReason.textContent = b.stopped && b.stop_reason ? b.stop_reason : "";
    var feeModelEl = $("bot-fee-model");
    if (feeModelEl) feeModelEl.textContent = feeSourceLine(b);
    var s = b.stats || {};
    $("bot-ntrades").textContent = s.closed_trades == null ? "\u2014" : s.closed_trades + (s.win_rate_pct == null ? "" : " \u00b7 " + Math.round(s.win_rate_pct) + "% win");
    var st = b.settings || {};
    $("bot-tpd").textContent = b.trades_per_day == null ? "\u2014" : Number(b.trades_per_day).toFixed(2);
    $("bot-tf").textContent = st.timeframe || b.timeframe || "\u2014";
    $("bot-rt").textContent = st.round_trip_cost_pct == null ? "\u2014" : Number(st.round_trip_cost_pct).toFixed(2) + "%";
    $("bot-lev").textContent = Number(b.leverage || 1) + "x (max " + Number(b.leverage_max || 5) + "x)";
    $("bot-mode").textContent = b.maker_entry
      ? "Yes: limit at the signal price, " + Number(st.maker_fee_pct == null ? 0.10 : st.maker_fee_pct).toFixed(2) + "% fee"
      : "No: taker " + Number(st.taker_fee_pct == null ? 0.10 : st.taker_fee_pct).toFixed(2) + "% fee";
    $("bot-funding").textContent = usd(b.funding_paid) + " (paper est.)";
    $("bot-funding-note").textContent = b.funding_note || "";
    var levWarn = $("bot-lev-warn");
    if (levWarn) {
      if (b.leverage_warning) { levWarn.className = "banner warn"; levWarn.textContent = b.leverage_warning; }
      else { levWarn.className = "banner warn hidden"; levWarn.textContent = ""; }
    }
    var feeWarn = $("bot-fee-warn");
    if (feeWarn) {
      if (b.fee_warning) { feeWarn.className = "banner warn"; feeWarn.textContent = b.fee_warning; }
      else { feeWarn.className = "banner warn hidden"; feeWarn.textContent = ""; }
    }
    var dayMode = b.strategy === "daytrade";
    $("bot-rules").innerHTML = "<b>Rules:</b> " + esc(b.profile_label) + ". Risk per trade: " + esc(b.risk_note || "") +
      ". Size = risk amount / stop distance; stop distance = 1.5 x ATR(14) of the signal timeframe or the swing beyond the entry, whichever is further; " +
      "the size is cut to the bot's leverage ceiling (" + Number(b.leverage_max || 5) + "x) and the " + Number(b.liq_gap || 1.6) + "x liquidation gap. " +
      (dayMode ? "Exit when the 4h trend filter flips or the stop is hit. Entry rule: " + esc(b.day_entry || "current") +
        ". This is a DAY TRADING bot: it can go LONG or SHORT (shorts are labelled). " +
        "Leverage " + Number(b.leverage || 1) + "x (ceiling " + Number(b.leverage_max || 5) + "x). "
        : "Hard stop " + esc(st.stop) + ", exit when a candle closes below the " + esc(st.exit_ma) +
        "-bar average. This bot is long only. Leverage " + Number(b.leverage || 1) + "x (ceiling " + Number(b.leverage_max || 5) + "x). ") +
      (st.daily_only ? "Daily candles only: acts on a new trading day." :
        "Checked every 5 to 15 minutes on closed " + esc(tfName(st.timeframe)) + " candles; an entry is checked once per closed candle.") +
      " Entry: " + esc(b.entry_mode_label || (b.maker_entry ? "maker entry" : "taker entry")) +
      ". Round trip cost (fee plus slippage): " + (st.round_trip_cost_pct == null ? "\u2014" : Number(st.round_trip_cost_pct).toFixed(3) + "%") +
      ". Fee model: " + esc(feeSourceLine(b)) + " Data source: " + esc(b.data_source) + ".";
    var noteEl = $("bot-note");
    if (noteEl) { noteEl.textContent = b.note || ""; }
    renderScorecard(b);
    renderCalculator(b);
    chart($("bot-chart"), $("bot-chart-start"), $("bot-chart-end"), b.curve, b.starting_balance);

    var pending = (b.pending_orders || []).map(function (o) {
      return '<article class="pos"><div class="pos-head"><span class="pos-pair">' + esc(o.pair) + ' <span class="tag info">LIMIT WAITING</span></span></div>' +
        '<div class="kv"><span>Maker limit order</span><b>' + (o.side === "short" ? "SELL SHORT at " : "BUY at ") + price(o.limit, b.market) + "</b></div>" +
        '<div class="kv"><span>Hard stop if filled</span><b>' + price(o.stop, b.market) + "</b></div>" +
        '<p class="reason">Fills only if a later candle trades through the limit within ' + esc(o.expires_candles) +
        " candles (maker fee " + Number(st.maker_fee_pct == null ? 0.10 : st.maker_fee_pct).toFixed(2) + "%, no entry slippage); otherwise it is cancelled. Placed " + esc(shortTime(o.placed_at)) + ".</p></article>";
    }).join("");
    $("bot-positions").innerHTML = pending + ((b.open_positions || []).length ? b.open_positions.map(function (p) {
      var isShort = p.side === "short";
      var liqRows = "";
      if (p.liquidation_price) {
        liqRows = '<div class="kv stop"><span>Liquidation price (paper est.)</span><b>' + price(p.liquidation_price, b.market) + "</b></div>" +
          '<div class="kv dist"><span>Distance to liquidation</span><b>' + Number(p.distance_to_liquidation_pct).toFixed(2) + "%</b></div>";
      }
      return '<article class="pos">' +
        '<div class="pos-head"><span class="pos-pair">' + esc(p.pair) + (isShort ? ' <span class="tag sell">SHORT</span>' : "") + '</span>' +
        '<span class="pos-pnl ' + tone(p.unrealized_pnl) + '">' + signedUsd(p.unrealized_pnl) + " (" + pct(p.unrealized_pnl_pct) + ")</span></div>" +
        '<div class="kv"><span>Leverage</span><b>' + Number(p.leverage || 1) + "x</b></div>" +
        '<div class="kv"><span>Position size</span><b>' + usd(p.notional) + "</b></div>" +
        '<div class="kv"><span>Margin used</span><b>' + usd(p.margin_used) + "</b></div>" +
        liqRows +
        '<div class="kv"><span>Funding cost so far (paper est.)</span><b>' + usd(p.funding_cost) + " at " + Number(p.funding_rate_annual_pct || 8).toFixed(0) + "% a year on the borrowed part</b></div>" +
        '<div class="kv"><span>Entry mode</span><b>' + (p.fee_mode === "maker"
          ? "maker entry (" + Number(st.maker_fee_pct == null ? 0.10 : st.maker_fee_pct).toFixed(2) + "%)"
          : "taker entry (" + Number(st.taker_fee_pct == null ? 0.10 : st.taker_fee_pct).toFixed(2) + "%)") + "</b></div>" +
        '<div class="kv stop"><span>Hard stop</span><b>' + price(p.stop_price, b.market) + "</b></div>" +
        '<div class="kv dist"><span>Distance to stop</span><b>' + Number(p.distance_to_stop_pct).toFixed(2) + "%</b></div>" +
        '<div class="kv"><span>Last price</span><b>' + price(p.last_price, b.market) + "</b></div>" +
        '<div class="kv"><span>' + (isShort ? "Sold short at" : "Bought at") + '</span><b>' + price(p.entry_price, b.market) + "</b></div>" +
        '<div class="kv"><span>Amount</span><b>' + qty(p.qty) + " (" + usd(p.notional) + ")</b></div>" +
        '<div class="kv"><span>Risk at stop</span><b>' + usd(p.risk_amount) + " (" + Number(p.risk_pct).toFixed(2) + "% of equity)</b></div>" +
        '<div class="kv"><span>Opened</span><b>' + shortTime(p.entry_time) + "</b></div>" +
        '<p class="reason"><b>Why ' + (isShort ? "shorted" : "bought") + ':</b> ' + esc(p.entry_reason) + "</p></article>";
    }).join("") : '<div class="empty">No open position. The bot is waiting for a signal that meets all its rules.</div>');

    var mk = b.market_checks || [];
    $("bot-market").innerHTML = mk.length ? mk.map(function (m) {
      var chip = function (label, on) { return '<span class="chip ' + (on ? "yes" : "no") + '">' + (on ? "\u2713 " : "\u2717 ") + esc(label) + "</span>"; };
      if (b.strategy === "daytrade") {
        var trend = m.trend_4h || "flat";
        return '<div class="mkt-pair"><div class="mkt-head"><span>' + esc(m.pair) + '</span><span>' + price(m.price, b.market) + "</span></div>" +
          '<div class="chips">' + chip("4h trend: " + trend, trend !== "flat") + chip("15m long trigger", m.fresh_high) + "</div>" +
          '<div class="mkt-note">' + esc(m.filter_reason || "") + " Close " + price(m.close, b.market) +
          " \u00b7 4h avg " + price(m.ma, b.market) + " \u00b7 20-bar high " + price(m.prior_high, b.market) +
          " \u00b7 20-bar low " + price(m.prior_low, b.market) + " \u00b7 ATR " + price(m.atr, b.market) +
          (m.candle_time ? " \u00b7 candle " + esc(m.candle_time) : "") + "</div></div>";
      }
      return '<div class="mkt-pair"><div class="mkt-head"><span>' + esc(m.pair) + '</span><span>' + price(m.price, b.market) + "</span></div>" +
        '<div class="chips">' + chip("Above " + st.ma_period + "-bar avg", m.above_ma) + chip("Fresh " + st.breakout + "-bar high", m.fresh_high) + chip(st.ma_period + "-bar avg rising", m.ma_rising) + "</div>" +
        '<div class="mkt-note">Close ' + price(m.close, b.market) + " \u00b7 " + esc(st.ma_period) + "-bar avg " + price(m.ma, b.market) +
        " \u00b7 last " + esc(st.breakout) + "-bar high " + price(m.prior_high, b.market) + " \u00b7 ATR " + price(m.atr, b.market) +
        (m.candle_time ? " \u00b7 candle " + esc(m.candle_time) : "") + "</div></div>";
    }).join("") : '<div class="muted">No market check yet.</div>';

    var tagText = { stop: "Stop loss", stop_gap: "Stop gap", trend_break: "Trend break", end_of_data: "End of data",
                    liquidation: "Liquidation", filter_flip: "4h flip", config_change: "Setting change" };
    var tagClass = { stop: "stop", stop_gap: "stop", trend_break: "trend", end_of_data: "end",
                     liquidation: "stop", filter_flip: "trend", config_change: "trend" };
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
        (t.funding ? " \u00b7 funding " + usd(t.funding) : "") + (t.fee_mode === "maker" ? " \u00b7 maker entry" : "") + "</div>" +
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
  function saveTokenValue(value) { try { if (value) localStorage.setItem(TOKEN_KEY, value); else localStorage.removeItem(TOKEN_KEY); } catch (e) {} }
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
    if (needAuth && !tok) throw new Error(TOKEN_HELP);
    if (tok) h.Authorization = "Bearer " + tok;
    return h;
  }
  function ghErrorMessage(res, j) {
    if (res.status === 401 || res.status === 403 || res.status === 404) return TOKEN_HELP;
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
    if (note) note.textContent = "Data and rule: " + marketName(marketSel.value) + " on " + symSel.value + " at " + tfName(tfSel.value) +
      ". Rule: the " + marketName(marketSel.value).toLowerCase() + " trend rule on " + tfShort(tfSel.value) + " closed candles (the bot picks it)." +
      (marketSel.value === "stock" ? " Stocks have daily data only." : (marketSel.value === "forex" && tfSel.value !== "1d" ? " Forex intraday uses 15m bid data resampled." : ""));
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
    return validateCommonFields({
      name: readRaw("new-name"), market: readRaw("new-market"), symbol: readRaw("new-symbol"),
      timeframe: readRaw("new-timeframe"), checkSymbol: true, strategy: "trend",
      wallet: readNum("new-wallet"), durationRaw: readRaw("new-duration"), capRaw: readRaw("new-cap"),
      riskMode: readRaw("new-risk-mode"), riskValue: readNum("new-risk-value"),
      leverage: readNum("new-leverage"), leverageMax: 5, maxAllowed: 5,
      ceilingNote: " for a new bot", feeMode: readRaw("new-fee-mode"), slippageMode: readRaw("new-slippage-mode")
    });
  }
  function createBotFromForm() {
    var err = validateCreate();
    if (err) { setText("create-result", err, true); return; }
    var name = readRaw("new-name");
    var market = readRaw("new-market");
    var symbol = readRaw("new-symbol");
    var timeframe = readRaw("new-timeframe");
    var wallet = readNum("new-wallet");
    var durRaw = readRaw("new-duration");
    var capRaw = readRaw("new-cap");
    var riskMode = readRaw("new-risk-mode");
    var riskInput = readNum("new-risk-value");
    var leverage = readNum("new-leverage");
    var tf = timeframe;
    var source = market === "crypto" ? "kraken" : (market === "stock" ? "yahoo" : (tf === "1d" ? "yahoo" : "histdata"));
    var profile = market;
    setText("create-result", "Saving the new bot...", false);
    $("create-bot-btn").disabled = true;
    readRegistry().then(function (r) {
      var ids = (r.doc.bots || []).map(function (b) { return b.id; });
      var base = slugId(name), id = base, n = 2;
      while (ids.indexOf(id) >= 0) { id = base.slice(0, 24) + "-" + n; n++; }
      var entry = { id: id, name: name, market: market, symbol: symbol, data_source: source, timeframe: tf,
        enabled: true, wallet: wallet, profile: profile, strategy: "trend", leverage: leverage, leverage_max: 5,
        risk_mode: riskMode, risk_value: riskMode === "pct" ? riskInput / 100 : riskInput,
        maker_entry: readRaw("new-fee-mode") === "maker", slippage_mode: readRaw("new-slippage-mode") };
      if (durRaw !== "" && durRaw != null) entry.duration_days = Number(durRaw);
      if (capRaw !== "" && capRaw != null) entry.loss_cap_usd = Number(capRaw);
      r.doc.bots = (r.doc.bots || []).concat([entry]);
      return writeRegistry(r.doc, r.sha, "bot: add " + id + " from dashboard");
    }).then(function () {
      setText("create-result", "Created " + name + ". It starts on the next check (5 to 15 minutes).", false);
    }).catch(function (e) {
      setText("create-result", "Could not create the bot: " + (e && e.message ? e.message : "unknown error"), true);
    }).then(function () { $("create-bot-btn").disabled = false; load(); });
  }
  function fmtChangeVal(v) {
    if (v == null) return "(none)";
    if (Array.isArray(v)) return v.join(", ");
    if (v === true) return "true";
    if (v === false) return "false";
    return String(v);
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
      "bot-edit-timeframe": b.timeframe || (b.settings && b.settings.timeframe) || "",
      "bot-edit-wallet": b.wallet != null ? b.wallet : b.starting_balance,
      "bot-edit-duration": b.duration_days == null ? "" : b.duration_days,
      "bot-edit-cap": b.loss_cap_usd == null ? "" : b.loss_cap_usd,
      "bot-edit-risk-mode": riskMode,
      "bot-edit-risk-value": riskMode === "pct" ? Number(riskValue) * 100 : riskValue,
      "bot-edit-leverage": b.leverage == null ? 1 : b.leverage,
      "bot-edit-fee-mode": b.maker_entry ? "maker" : "taker",
      "bot-edit-slippage-mode": b.slippage_mode || "none"
    };
  }
  function populateEditForm(b) {
    var fresh = currentBotId !== b.id;
    currentBotId = b.id;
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
        ? "This bot trades several assets (" + (b.symbols || []).join(", ") + "). Edit data/bots.json to change that list."
        : (b.strategy === "daytrade" ? "This is a day trade bot: the timeframe stays 15m (4h trend filter)." : "");
      var vals = editValues(b);
      Object.keys(vals).forEach(function (id) {
        var el = $(id);
        if (el) { el.value = String(vals[id] == null ? "" : vals[id]); el.dataset.dirty = ""; }
      });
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
    }
    renderRecentChanges(b);
  }
  function saveBotSettings() {
    if (!currentBotId || !lastData) return;
    var bid = currentBotId;
    var botNow = (lastData.bots || []).filter(function (x) { return x.id === bid; })[0];
    if (!botNow) { setText("bot-edit-result", "This bot is not in the dashboard data. Reload first.", true); return; }
    var multi = (botNow.symbols || []).length !== 1;
    var levMax = Number(botNow.leverage_max || 5);
    var v = {
      name: readRaw("bot-edit-name"), market: botNow.market,
      symbol: multi ? (botNow.symbols || [])[0] : readRaw("bot-edit-symbol"), checkSymbol: !multi,
      timeframe: readRaw("bot-edit-timeframe"), strategy: botNow.strategy,
      wallet: readNum("bot-edit-wallet"), durationRaw: readRaw("bot-edit-duration"), capRaw: readRaw("bot-edit-cap"),
      riskMode: readRaw("bot-edit-risk-mode"), riskValue: readNum("bot-edit-risk-value"),
      leverage: readNum("bot-edit-leverage"),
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
    setText("bot-edit-result", "Saving...", false);
    readRegistry().then(function (r) {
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
      var newRiskValue = v.riskMode === "pct" ? v.riskValue / 100 : v.riskValue;
      note("risk_mode", bot.risk_mode || "pct", v.riskMode);
      note("risk_value", bot.risk_value, newRiskValue);
      note("leverage", bot.leverage, v.leverage);
      note("maker_entry", !!bot.maker_entry, v.feeMode === "maker");
      note("slippage_mode", bot.slippage_mode || "none", v.slippageMode);
      bot.name = v.name;
      if (!multi) bot.symbol = newSymbol;
      bot.timeframe = newTf;
      bot.wallet = v.wallet;
      if (v.durationRaw === "") delete bot.duration_days; else bot.duration_days = Number(v.durationRaw);
      if (v.capRaw === "") delete bot.loss_cap_usd; else bot.loss_cap_usd = Number(v.capRaw);
      bot.risk_mode = v.riskMode;
      bot.risk_value = newRiskValue;
      bot.leverage = v.leverage;
      bot.maker_entry = v.feeMode === "maker";
      if (v.slippageMode === "none") delete bot.slippage_mode; else bot.slippage_mode = v.slippageMode;
      return writeRegistry(r.doc, r.sha, "bot: edit settings for " + bid + " from dashboard").then(function () {
        return { bot: bot, changes: changes };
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
        local.risk_mode = bot.risk_mode; local.risk_value = bot.risk_value;
        local.leverage = bot.leverage; local.maker_entry = !!bot.maker_entry;
        local.slippage_mode = bot.slippage_mode || "none";
        local.settings = local.settings || {};
        local.settings.timeframe = newTf;
        local.settings.leverage = bot.leverage;
        local.settings.risk_mode = bot.risk_mode; local.settings.risk_value = bot.risk_value;
        local.settings.maker_entry = !!bot.maker_entry; local.settings.slippage_mode = local.slippage_mode;
        local.recent_changes = (local.recent_changes || []).concat(res.changes).slice(-5);
      }
      var target = (symbolChanged ? newSymbol : "") + (symbolChanged && tfChanged ? " on " : "") + (tfChanged ? tfShort(newTf) : "");
      var msg = "Saved. The next check uses the new values.";
      if ((symbolChanged || tfChanged) && openPairs.length) {
        msg = "Saved. The open trade in " + openPairs.join(", ") + " will close at market at the next check with the normal fees and slippage, then the bot switches to " + target + ".";
      } else if (symbolChanged || tfChanged) {
        msg = "Saved. The next check switches the bot to " + target + ". No trade is open.";
      }
      currentBotId = null;
      if (lastData && local) renderBot(lastData, bid);
      setText("bot-edit-result", msg, false);
    }).catch(function (e) {
      setText("bot-edit-result", "Could not save: " + (e && e.message ? e.message : "unknown error"), true);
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
      if (lastData) {
        lastData.bots = (lastData.bots || []).filter(function (x) { return x.id !== bid; });
        lastData.scorecards = (lastData.scorecards || []).filter(function (x) { return x.id !== bid; });
        if (lastData.total && lastData.total.bots != null) lastData.total.bots = Math.max(0, lastData.total.bots - 1);
      }
      currentBotId = null;
      location.hash = "#/";
      if (lastData) renderHome(lastData);
      var msg = "Deleted " + b.name + ". Removed from data/bots.json. Archived to " + archive + "/ (kept for restore by hand).";
      var homeRes = $("home-result");
      if (homeRes) { homeRes.textContent = msg; homeRes.className = "refresh-result small"; }
      setText("token-result", "Deleted " + b.name + " and archived it to " + archive + "/.", false);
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
  function initControl() {
    var tokEl = $("gh-token");
    if (tokEl) tokEl.value = getToken();
    if ($("save-token")) $("save-token").addEventListener("click", function () {
      var v = ($("gh-token").value || "").trim();
      saveTokenValue(v);
      setText("token-result", v ? "Token saved in this browser only." : "No token saved.", false);
    });
    if ($("clear-token")) $("clear-token").addEventListener("click", function () {
      saveTokenValue(""); if ($("gh-token")) $("gh-token").value = "";
      setText("token-result", "Token cleared from this browser.", false);
    });
    if ($("new-market")) $("new-market").addEventListener("change", function () { fillCreateOptions(false); });
    if ($("new-symbol")) $("new-symbol").addEventListener("change", function () { fillCreateOptions(true); });
    if ($("new-timeframe")) $("new-timeframe").addEventListener("change", function () { fillCreateOptions(true); });
    if ($("create-bot-btn")) $("create-bot-btn").addEventListener("click", createBotFromForm);
    if ($("bot-save-settings")) $("bot-save-settings").addEventListener("click", saveBotSettings);
    if ($("bot-restart")) $("bot-restart").addEventListener("click", restartBot);
    if ($("bot-delete-btn")) $("bot-delete-btn").addEventListener("click", openDeleteConfirm);
    if ($("bot-delete-confirm-btn")) $("bot-delete-confirm-btn").addEventListener("click", deleteBotNow);
    if ($("bot-delete-cancel-btn")) $("bot-delete-cancel-btn").addEventListener("click", closeDeleteConfirm);
    ["bot-edit-name", "bot-edit-symbol", "bot-edit-timeframe", "bot-edit-wallet", "bot-edit-duration",
     "bot-edit-cap", "bot-edit-risk-mode", "bot-edit-risk-value", "bot-edit-leverage",
     "bot-edit-fee-mode", "bot-edit-slippage-mode"].forEach(function (id) {
      var el = $(id);
      if (el) el.addEventListener("input", function () { el.dataset.dirty = "1"; });
      if (el) el.addEventListener("change", function () { el.dataset.dirty = "1"; });
    });
    fillCreateOptions(false);
  }

  function route() {
    var hash = location.hash || "#/";
    var m = hash.match(/^#\/bot\/(.+)$/);
    var home = $("home"), page = $("botpage");
    if (m) {
      home.className = "hidden"; page.className = "";
      if (lastData) renderBot(lastData, decodeURIComponent(m[1]));
      window.scrollTo(0, 0);
    } else {
      page.className = "hidden"; home.className = "";
      if (lastData) renderHome(lastData);
    }
  }

  function render(d) {
    lastData = d;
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
  }

  $("refresh").addEventListener("click", refreshNow);
  $("bot-refresh").addEventListener("click", refreshNow);
  window.addEventListener("hashchange", route);
  initControl();
  load();
  setInterval(load, 60000);
  setInterval(function () { if (lastData) route(); }, 15000);
})();
