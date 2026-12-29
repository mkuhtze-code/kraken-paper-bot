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
  function botStateLabel(b) {
    if (!b.enabled) return "OFF";
    return b.paused ? "PAUSED" : "ON";
  }
  function homeStateText(d) {
    var bots = d.bots || [];
    var on = 0, paused = 0, off = 0;
    bots.forEach(function (b) {
      if (!b.enabled) { off++; } else if (b.paused) { paused++; } else { on++; }
    });
    var text = on + " of " + bots.length + " ON";
    if (paused) text += ", " + paused + " paused";
    if (off) text += ", " + off + " off";
    return text + (d.global_paused ? " \u00b7 global pause ON" : " \u00b7 not paused");
  }
  function botStateText(b) {
    var label = botStateLabel(b);
    if (!b.enabled) return label + " (switched off)";
    if (b.paused) return label;
    return label + " \u00b7 not paused";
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
    var pausedEl = $(prefix === "bot-" ? "bot-paused" : "paused"), stale = $(prefix === "bot-" ? "bot-stale" : "stale");
    var paused = bot ? bot.paused : d.global_paused;
    var why = bot ? (bot.paused_reason || (bot.enabled ? "Paused by owner (this bot only)" : "This bot is switched off")) : "Global kill switch is ON";
    var stateText = bot ? botStateText(bot) : homeStateText(d);
    if (stateEl) { stateEl.textContent = "Bot state: " + stateText; }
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
        line.textContent = "No check since " + hhmm(lc.ts) + ", the schedule may be delayed";
        dot.className = "dot warn"; stale.className = "banner warn";
        stale.innerHTML = "No check since " + esc(hhmm(lc.ts)) + ", the schedule may be delayed." +
          "<span class=\"banner-sub\">Bot state: " + esc(stateText) + ". The bots are not paused by this message. " +
          "GitHub can delay scheduled runs. Tap Refresh now to reload; a manual run in the Actions tab ticks now.</span>";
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

    var box = $("bots");
    box.innerHTML = (d.bots || []).map(function (b) {
      var state = !b.enabled ? "OFF" : (b.paused ? "PAUSED" : "ON");
      var cls = !b.enabled ? "off" : (b.paused ? "pause" : "on");
      var lc = b.last_check;
      return '<a class="botcard" href="#/bot/' + encodeURIComponent(b.id) + '">' +
        '<div class="botcard-head"><span class="botname">' + esc(b.name) + '</span><span class="estate ' + cls + '">' + state + "</span></div>" +
        '<div class="botmeta muted small">' + esc(marketName(b.market)) + " \u00b7 " + esc(b.symbols.join(", ")) + " \u00b7 " + esc(tfShort(b.timeframe)) + "</div>" +
        '<div class="botcard-nums">' +
        '<div><span class="label">Equity</span><b>' + usd(b.equity) + "</b></div>" +
        '<div><span class="label">Since start</span><b class="' + tone(b.pnl) + '">' + pct(b.pnl_pct) + "</b></div>" +
        '<div><span class="label">Today</span><b class="' + tone(b.today_pnl) + '">' + pct(b.today_pnl_pct) + "</b></div>" +
        "</div>" +
        '<div class="botcard-foot muted small">Last checked ' + ago(lc && lc.ts) + (lc && !lc.ok ? " \u00b7 data error" : "") + " \u203a</div>" +
        "</a>";
    }).join("") || '<div class="empty">No bots in data/bots.json yet.</div>';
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
    var s = b.stats || {};
    $("bot-ntrades").textContent = s.closed_trades == null ? "\u2014" : s.closed_trades + (s.win_rate_pct == null ? "" : " \u00b7 " + Math.round(s.win_rate_pct) + "% win");
    var st = b.settings || {};
    $("bot-tpd").textContent = b.trades_per_day == null ? "\u2014" : Number(b.trades_per_day).toFixed(2);
    $("bot-tf").textContent = st.timeframe || b.timeframe || "\u2014";
    $("bot-rt").textContent = st.round_trip_cost_pct == null ? "\u2014" : Number(st.round_trip_cost_pct).toFixed(2) + "%";
    var feeWarn = $("bot-fee-warn");
    if (feeWarn) {
      if (b.fee_warning) { feeWarn.className = "banner warn"; feeWarn.textContent = b.fee_warning; }
      else { feeWarn.className = "banner warn hidden"; feeWarn.textContent = ""; }
    }
    $("bot-rules").innerHTML = "<b>Rules:</b> " + esc(b.profile_label) + ". Risk " + Number(st.risk_pct).toFixed(0) +
      "% of this bot's equity per trade (cap 1%), hard stop " + esc(st.stop) + ", exit when a candle closes below the " +
      esc(st.exit_ma) + "-bar average. " + (st.daily_only ? "Daily candles only: acts on a new trading day." :
        "Checked every 5 to 15 minutes on closed " + esc(tfName(st.timeframe)) + " candles; a buy is checked once per closed candle.") +
      " Round trip cost (fee plus slippage): " + (st.round_trip_cost_pct == null ? "\u2014" : Number(st.round_trip_cost_pct).toFixed(2) + "%") +
      ". Data source: " + esc(b.data_source) + ".";
    chart($("bot-chart"), $("bot-chart-start"), $("bot-chart-end"), b.curve, b.starting_balance);

    $("bot-positions").innerHTML = (b.open_positions || []).length ? b.open_positions.map(function (p) {
      return '<article class="pos">' +
        '<div class="pos-head"><span class="pos-pair">' + esc(p.pair) + '</span>' +
        '<span class="pos-pnl ' + tone(p.unrealized_pnl) + '">' + signedUsd(p.unrealized_pnl) + " (" + pct(p.unrealized_pnl_pct) + ")</span></div>" +
        '<div class="kv stop"><span>Hard stop</span><b>' + price(p.stop_price, b.market) + "</b></div>" +
        '<div class="kv dist"><span>Distance to stop</span><b>' + Number(p.distance_to_stop_pct).toFixed(2) + "%</b></div>" +
        '<div class="kv"><span>Last price</span><b>' + price(p.last_price, b.market) + "</b></div>" +
        '<div class="kv"><span>Bought at</span><b>' + price(p.entry_price, b.market) + "</b></div>" +
        '<div class="kv"><span>Amount</span><b>' + qty(p.qty) + " (" + usd(p.market_value) + ")</b></div>" +
        '<div class="kv"><span>Risk at stop</span><b>' + usd(p.risk_amount) + " (" + Number(p.risk_pct).toFixed(2) + "% of equity)</b></div>" +
        '<div class="kv"><span>Opened</span><b>' + shortTime(p.entry_time) + "</b></div>" +
        '<p class="reason"><b>Why bought:</b> ' + esc(p.entry_reason) + "</p></article>";
    }).join("") : '<div class="empty">No open position. The bot is waiting for a confirmed up-trend.</div>';

    var mk = b.market_checks || [];
    $("bot-market").innerHTML = mk.length ? mk.map(function (m) {
      var chip = function (label, on) { return '<span class="chip ' + (on ? "yes" : "no") + '">' + (on ? "\u2713 " : "\u2717 ") + esc(label) + "</span>"; };
      return '<div class="mkt-pair"><div class="mkt-head"><span>' + esc(m.pair) + '</span><span>' + price(m.price, b.market) + "</span></div>" +
        '<div class="chips">' + chip("Above " + st.ma_period + "-bar avg", m.above_ma) + chip("Fresh " + st.breakout + "-bar high", m.fresh_high) + chip(st.ma_period + "-bar avg rising", m.ma_rising) + "</div>" +
        '<div class="mkt-note">Close ' + price(m.close, b.market) + " \u00b7 " + esc(st.ma_period) + "-bar avg " + price(m.ma, b.market) +
        " \u00b7 last " + esc(st.breakout) + "-bar high " + price(m.prior_high, b.market) + " \u00b7 ATR " + price(m.atr, b.market) +
        (m.candle_time ? " \u00b7 candle " + esc(m.candle_time) : "") + "</div></div>";
    }).join("") : '<div class="muted">No market check yet.</div>';

    var tagText = { stop: "Stop loss", stop_gap: "Stop gap", trend_break: "Trend break", end_of_data: "End of data" };
    var tagClass = { stop: "stop", stop_gap: "stop", trend_break: "trend", end_of_data: "end" };
    $("bot-trades").innerHTML = (b.recent_trades || []).length ? b.recent_trades.map(function (t) {
      var cls = t.pnl > 0 ? "win" : t.pnl < 0 ? "loss" : "";
      return '<article class="trade ' + cls + '">' +
        '<div class="trade-head"><span class="trade-pair">' + esc(t.pair) + "<small>" + qty(t.qty) + "</small></span>" +
        '<span class="trade-pnl ' + tone(t.pnl) + '">' + signedUsd(t.pnl) + " (" + pct(t.pnl_pct) + ")</span></div>" +
        '<div class="trade-line">Bought ' + price(t.entry_price, b.market) + " \u2192 sold " + price(t.exit_price, b.market) +
        '<span class="tag ' + (tagClass[t.exit_kind] || "end") + '">' + esc(tagText[t.exit_kind] || t.exit_kind) + "</span></div>" +
        '<div class="trade-line muted">' + shortTime(t.entry_time) + " \u2192 " + shortTime(t.exit_time) + " \u00b7 fees " + usd(t.fees) + "</div>" +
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

  function load() {
    var btns = [$("refresh"), $("bot-refresh")];
    btns.forEach(function (b) { if (b) b.disabled = true; });
    fetch(DATA_URL + "?t=" + Date.now(), { cache: "no-store" })
      .then(function (res) { if (!res.ok) throw new Error("HTTP " + res.status); return res.json(); })
      .then(render)
      .catch(function (err) { fail(err && err.message ? err.message : "network error"); })
      .then(function () { btns.forEach(function (b) { if (b) b.disabled = false; }); });
  }

  $("refresh").addEventListener("click", load);
  $("bot-refresh").addEventListener("click", load);
  window.addEventListener("hashchange", route);
  load();
  setInterval(load, 60000);
  setInterval(function () { if (lastData) route(); }, 15000);
})();
