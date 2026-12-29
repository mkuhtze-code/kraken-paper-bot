/* Phone dashboard for the paper-trading bot. Read-only: it only fetches JSON. */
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

  function tone(value) {
    return value > 0 ? "up" : value < 0 ? "down" : "flat";
  }

  function price(value) {
    var n = Number(value);
    if (!isFinite(n)) return "\u2014";
    if (Math.abs(n) >= 1) {
      return "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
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

  var lastData = null;

  function renderChart(curve, startBalance) {
    var box = $("chart");
    if (!curve || curve.length < 2) {
      box.innerHTML = '<div class="empty" style="margin:14px 0 0">The equity chart fills in after the next few checks.</div>';
      $("chart-start").textContent = "\u2014";
      $("chart-end").textContent = "\u2014";
      return;
    }
    var W = 320, H = 130, padL = 4, padR = 4, padT = 10, padB = 10;
    var values = curve.map(function (p) { return Number(p.e); });
    var lo = Math.min.apply(null, values.concat([startBalance]));
    var hi = Math.max.apply(null, values.concat([startBalance]));
    if (hi === lo) { hi += 1; lo -= 1; }
    var span = hi - lo;
    var x = function (i) { return padL + (W - padL - padR) * (i / (curve.length - 1)); };
    var y = function (v) { return padT + (H - padT - padB) * (1 - (v - lo) / span); };

    var pts = curve.map(function (p, i) { return x(i).toFixed(1) + "," + y(Number(p.e)).toFixed(1); });
    var line = pts.join(" ");
    var area = "M" + x(0).toFixed(1) + "," + (H - padB) + " L" + pts.join(" L") + " L" + x(curve.length - 1).toFixed(1) + "," + (H - padB) + " Z";
    var last = values[values.length - 1];
    var color = last >= startBalance ? "#3fb950" : "#ff6b61";
    var baseY = y(startBalance).toFixed(1);

    var svg = '<svg viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" role="img" aria-label="Equity curve">' +
      '<line x1="0" x2="' + W + '" y1="' + baseY + '" y2="' + baseY + '" stroke="#3a4a5c" stroke-width="1" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>' +
      '<path d="' + area + '" fill="' + color + '" fill-opacity="0.12"/>' +
      '<polyline points="' + line + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>' +
      "</svg>";
    box.innerHTML = svg;
    $("chart-start").textContent = shortTime(curve[0].t) + " \u00b7 " + usd(curve[0].e, 0);
    $("chart-end").textContent = shortTime(curve[curve.length - 1].t) + " \u00b7 " + usd(last, 0);
  }

  function renderPositions(list) {
    var box = $("positions");
    if (!list || !list.length) {
      box.innerHTML = '<div class="empty">No open positions. The bot is waiting for a confirmed up-trend on a closed 4h candle.</div>';
      return;
    }
    box.innerHTML = list.map(function (p) {
      return '<article class="pos">' +
        '<div class="pos-head"><span class="pos-pair">' + esc(p.pair) + '</span>' +
        '<span class="pos-pnl ' + tone(p.unrealized_pnl) + '">' + signedUsd(p.unrealized_pnl) + " (" + pct(p.unrealized_pnl_pct) + ")</span></div>" +
        '<div class="kv stop"><span>Hard stop</span><b>' + price(p.stop_price) + "</b></div>" +
        '<div class="kv dist"><span>Distance to stop</span><b>' + Number(p.distance_to_stop_pct).toFixed(2) + "% (" + usd(p.distance_to_stop_usd) + ")</b></div>" +
        '<div class="kv"><span>Live price</span><b>' + price(p.last_price) + "</b></div>" +
        '<div class="kv"><span>Bought at</span><b>' + price(p.entry_price) + "</b></div>" +
        '<div class="kv"><span>Amount</span><b>' + qty(p.qty) + " (" + usd(p.market_value) + ")</b></div>" +
        '<div class="kv"><span>Risk at stop</span><b>' + usd(p.risk_amount) + " (" + Number(p.risk_pct).toFixed(2) + "% of equity)</b></div>" +
        '<div class="kv"><span>Opened</span><b>' + shortTime(p.entry_time) + "</b></div>" +
        '<p class="reason"><b>Why bought:</b> ' + esc(p.entry_reason) + "</p>" +
        "</article>";
    }).join("");
  }

  function renderMarket(list, settings) {
    var box = $("market");
    if (!list || !list.length) {
      box.innerHTML = '<div class="muted">No market check yet.</div>';
      return;
    }
    var maN = (settings && settings.ma_period) || 100;
    var brkN = (settings && settings.breakout) || 55;
    box.innerHTML = list.map(function (m) {
      var chip = function (label, on) { return '<span class="chip ' + (on ? "yes" : "no") + '">' + (on ? "\u2713 " : "\u2717 ") + esc(label) + "</span>"; };
      return '<div class="mkt-pair">' +
        '<div class="mkt-head"><span>' + esc(m.pair) + "</span><span>" + price(m.price) + "</span></div>" +
        '<div class="chips">' +
        chip("Above " + maN + "-bar avg", m.above_ma) +
        chip("Fresh " + brkN + "-bar high", m.fresh_high) +
        chip(maN + "-bar avg rising", m.ma_rising) +
        "</div>" +
        '<div class="mkt-note">4h close ' + price(m.close) + " \u00b7 " + esc(maN) + "-bar average " + price(m.ma) + " \u00b7 last " + esc(brkN) + "-bar high " + price(m.prior_high) + "</div>" +
        "</div>";
    }).join("");
  }

  function renderTrades(list) {
    var box = $("trades");
    if (!list || !list.length) {
      box.innerHTML = '<div class="empty">No closed trades yet. A trade is listed here once the bot sells.</div>';
      return;
    }
    var tagText = { stop: "Stop loss", trend_break: "Trend break", end_of_data: "End of data" };
    var tagClass = { stop: "stop", trend_break: "trend", end_of_data: "end" };
    box.innerHTML = list.map(function (t) {
      var cls = t.pnl > 0 ? "win" : t.pnl < 0 ? "loss" : "";
      return '<article class="trade ' + cls + '">' +
        '<div class="trade-head"><span class="trade-pair">' + esc(t.pair) + "<small>" + qty(t.qty) + "</small></span>" +
        '<span class="trade-pnl ' + tone(t.pnl) + '">' + signedUsd(t.pnl) + " (" + pct(t.pnl_pct) + ")</span></div>" +
        '<div class="trade-line">Bought ' + price(t.entry_price) + " \u2192 sold " + price(t.exit_price) +
        '<span class="tag ' + (tagClass[t.exit_kind] || "end") + '">' + esc(tagText[t.exit_kind] || t.exit_kind) + "</span></div>" +
        '<div class="trade-line muted">' + shortTime(t.entry_time) + " \u2192 " + shortTime(t.exit_time) + " \u00b7 fees " + usd(t.fees) + "</div>" +
        '<p class="reason"><b>Exit:</b> ' + esc(t.exit_reason) + "</p>" +
        "</article>";
    }).join("");
  }

  function renderLog(list) {
    var box = $("log");
    if (!list || !list.length) {
      box.innerHTML = '<div class="muted">No decisions logged yet.</div>';
      return;
    }
    var rows = list.slice().reverse().map(function (r) {
      var tagCls = "info", tagTxt = esc(r.kind);
      if (r.kind === "trade") { tagCls = r.action === "BUY" ? "buy" : "sell"; tagTxt = r.action === "BUY" ? "Bought" : "Sold"; }
      else if (r.kind === "error") { tagCls = "err"; tagTxt = "Error"; }
      else if (r.action === "PAUSED" || r.action === "PAUSE") { tagCls = "pause"; tagTxt = "Paused"; }
      else if (r.action === "RESET") { tagCls = "pause"; tagTxt = "Reset"; }
      else if (r.kind === "skip") { tagTxt = "Skip"; }
      else if (r.kind === "check") { tagTxt = "Check"; }
      else if (r.kind === "system") { tagTxt = "Bot"; }
      return '<div class="log-entry"><div class="meta">' + esc(r.ts ? r.ts.replace("T", " ").replace("Z", " UTC") : "") +
        " \u00b7 " + esc(r.pair) + ' <span class="tag ' + tagCls + '">' + tagTxt + "</span></div>" +
        '<div class="txt">' + esc(r.reason) + "</div></div>";
    }).join("");
    box.innerHTML = rows;
  }

  function renderStatus(d) {
    var lc = d.last_check;
    var line = $("status-line"), sub = $("status-sub"), dot = $("dot");
    var paused = $("paused"), stale = $("stale");

    if (d.paused) {
      paused.className = "banner";
      paused.innerHTML = "Trading paused (kill switch ON)" +
        '<span class="banner-sub">' + esc(d.paused_reason || "Paused by owner") + ". No trades and no market checks. Last market check " + ago(lc && lc.ts) + ".</span>";
    } else {
      paused.className = "banner hidden";
    }

    var age = lc && lc.ts ? Date.now() / 1000 - lc.ts : null;
    if (d.paused) {
      line.textContent = "Paused";
      sub.textContent = "Read-only status \u00b7 no market checks while paused";
      dot.className = "dot warn";
      stale.className = "banner hidden";
    } else if (age == null) {
      line.textContent = "No check recorded yet";
      sub.textContent = "Read-only status";
      dot.className = "dot warn";
      stale.className = "banner hidden";
    } else {
      line.textContent = "Last checked " + ago(lc.ts);
      sub.textContent = "Runs every 15 minutes \u00b7 " + (lc.ok ? "last run OK" : "last run had API errors") + " \u00b7 read-only";
      if (age > 45 * 60) {
        dot.className = "dot bad";
        stale.className = "banner warn";
        stale.innerHTML = "The bot has not checked for over 45 minutes." +
          '<span class="banner-sub">The schedule may be paused or GitHub Actions may be down. Check the Actions tab on GitHub.</span>';
      } else if (!lc.ok) {
        dot.className = "dot warn";
        stale.className = "banner warn";
        stale.innerHTML = "Kraken data had a problem on the last run." +
          '<span class="banner-sub">' + esc((lc.errors || []).slice(0, 2).join(" ")) + " The bot will retry on the next run.</span>";
      } else {
        dot.className = "dot ok";
        stale.className = "banner hidden";
      }
    }
  }

  function render(d) {
    lastData = d;
    document.title = "Paper Bot \u00b7 " + signedUsd(d.pnl);
    renderStatus(d);

    $("equity").textContent = usd(d.equity);
    var pnlEl = $("pnl");
    pnlEl.className = "pnl " + tone(d.pnl);
    pnlEl.textContent = signedUsd(d.pnl) + " (" + pct(d.pnl_pct) + ") since start";
    $("cash").textContent = usd(d.cash);
    $("fees").textContent = usd(d.fees_paid);
    $("dd").textContent = "-" + Number(d.max_drawdown_pct || 0).toFixed(2) + "%";
    $("start").textContent = usd(d.starting_balance, 0);
    $("peak").textContent = usd(d.peak_equity, 0);
    var s = d.stats || {};
    $("ntrades").textContent = s.closed_trades == null ? "\u2014" : s.closed_trades + (s.win_rate_pct == null ? "" : " \u00b7 " + Math.round(s.win_rate_pct) + "% win");

    if (d.entries_blocked_by_drawdown) {
      var stale = $("stale");
      if (stale.className.indexOf("hidden") !== -1) {
        stale.className = "banner warn";
        stale.innerHTML = "Drawdown kill switch is active." +
          '<span class="banner-sub">Drawdown reached the ' + Number(d.drawdown_limit_pct).toFixed(0) + "% limit, so the bot takes no new entries. Exits still run.</span>";
      }
    }

    renderChart(d.curve, d.starting_balance);
    renderPositions(d.open_positions);
    renderMarket(d.market, d.settings);
    renderTrades(d.recent_trades);
    renderLog(d.recent_log);
    var rulesEl = $("rules");
    if (rulesEl && d.rules && d.settings) {
      rulesEl.textContent = "Rules " + d.rules.name + ". Hard stop " + Number(d.settings.stop_pct).toFixed(0) +
        "%, risk " + Number(d.settings.risk_pct).toFixed(0) + "% of equity per trade, exit on trend break.";
    }
    $("updated").textContent = " Page data from " + (d.generated_at ? d.generated_at.replace("T", " ").replace("Z", " UTC") : "unknown") + ".";
  }

  function showError(message) {
    var stale = $("stale");
    stale.className = "banner warn";
    stale.innerHTML = "Could not load the dashboard data." + '<span class="banner-sub">' + esc(message) + "</span>";
    $("status-line").textContent = "Data unavailable";
    $("dot").className = "dot bad";
  }

  function load() {
    var btn = $("refresh");
    btn.disabled = true;
    fetch(DATA_URL + "?t=" + Date.now(), { cache: "no-store" })
      .then(function (res) {
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.json();
      })
      .then(function (data) {
        render(data);
      })
      .catch(function (err) {
        showError(err && err.message ? err.message : "network error");
      })
      .then(function () {
        btn.disabled = false;
        btn.textContent = "Refresh now";
      });
  }

  $("refresh").addEventListener("click", load);
  load();
  setInterval(load, 60000); // auto refresh once a minute
  setInterval(function () { if (lastData) renderStatus(lastData); }, 15000); // keep "x minutes ago" fresh
})();
