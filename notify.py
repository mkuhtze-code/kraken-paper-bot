"""Owner alerts: one small plain-text webhook notifier.

Reads the webhook URL from the env secret NOTIFY_WEBHOOK_URL. Sends plain text
by default (works with ntfy.sh topic URLs and plain webhooks); posts JSON when
the URL contains "json". Never raises and never blocks a trade. Missing secret
is logged once and skipped.
"""
import datetime as dt
import json
import os
import tempfile
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
WEBHOOK_ENV = "NOTIFY_WEBHOOK_URL"
DEFAULT_STORE = os.path.join(ROOT, "data", "alerts.json")
_MISSING_LOGGED = False
HEARTBEAT_GAP_MINUTES = 45
HEARTBEAT_REPEAT_SECONDS = 6 * 3600


def _utcnow():
    return dt.datetime.now(dt.timezone.utc)


def _iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _money(value):
    try:
        return "${:,.2f}".format(float(value))
    except (TypeError, ValueError):
        return "$—"


def _store_path(store=None):
    return store or os.environ.get("NOTIFY_STORE") or DEFAULT_STORE


def load_store(store=None):
    path = _store_path(store)
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        if isinstance(doc, dict):
            doc.setdefault("recent", [])
            doc.setdefault("last_result", None)
            doc.setdefault("missing_logged", False)
            return doc
    except Exception:  # noqa: BLE001 - corrupt or missing log is fine
        pass
    return {"recent": [], "last_result": None, "missing_logged": False}


def _save_store(store, doc):
    path = _store_path(store)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".alerts.", dir=os.path.dirname(path))
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except Exception:  # noqa: BLE001 - alert log must never break a trade
        try:
            os.unlink(tmp)
        except Exception:  # noqa: BLE001
            pass


def _record(store, entry):
    doc = load_store(store)
    doc.setdefault("recent", []).append(entry)
    doc["recent"] = doc["recent"][-5:]
    doc["last_result"] = {
        "time": entry["time"], "ok": bool(entry.get("ok")), "skipped": bool(entry.get("skipped")),
        "detail": entry.get("detail", ""), "event": entry.get("event", ""), "bot": entry.get("bot", ""),
    }
    _save_store(store, doc)
    return doc


def send(message, url=None, store=None, timeout=5):
    """Send one short plain-text alert. Returns True only on a 2xx response."""
    global _MISSING_LOGGED
    text = str(message or "").strip()
    now_iso = _iso(_utcnow())
    entry = {"time": now_iso, "bot": text.splitlines()[0] if text else "", "event": "alert",
             "message": text, "ok": False, "skipped": False, "detail": ""}
    try:
        if url is None:
            url = (os.environ.get(WEBHOOK_ENV) or "").strip()
        if not text:
            entry["detail"] = "empty message"
            _record(store, entry)
            return False
        if not url:
            doc = load_store(store)
            if not doc.get("missing_logged") and not _MISSING_LOGGED:
                entry["skipped"] = True
                entry["detail"] = "NOTIFY_WEBHOOK_URL is not set; alert skipped"
                _record(store, entry)
                doc = load_store(store)
                doc["missing_logged"] = True
                _save_store(store, doc)
                _MISSING_LOGGED = True
            return False
        body = text.encode("utf-8")
        headers = {"User-Agent": "kraken-paper-bot-notify/1.0"}
        if "json" in str(url).lower():
            body = json.dumps({"text": text, "message": text, "title": text.splitlines()[0]}).encode("utf-8")
            headers["Content-Type"] = "application/json"
        else:
            headers["Content-Type"] = "text/plain; charset=utf-8"
        req = urllib.request.Request(str(url), data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", resp.getcode())
                if 200 <= int(status) < 300:
                    entry["ok"] = True
                    entry["detail"] = "sent (HTTP %s)" % status
                    doc = load_store(store)
                    doc["missing_logged"] = False
                    _save_store(store, doc)
                    _record(store, entry)
                    _MISSING_LOGGED = False
                    return True
                entry["detail"] = "HTTP %s" % status
        except urllib.error.HTTPError as exc:
            entry["detail"] = "HTTP %s" % exc.code
        except Exception as exc:  # noqa: BLE001 - failed send must never raise
            entry["detail"] = "%s: %s" % (type(exc).__name__, exc)
        _record(store, entry)
        return False
    except Exception:  # noqa: BLE001 - notifier must never break a trade or tick
        return False


def format_message(bot_name, lines):
    """Every alert starts with the bot name, then a few short lines."""
    name = str(bot_name or "Paper bot").strip() or "Paper bot"
    body = [str(line).strip() for line in lines if str(line).strip()]
    return "\n".join([name] + body)


def format_entry(bot_name, symbol, side, qty=None, price=None, notional=None):
    side_text = str(side or "long").lower()
    size = []
    if notional is not None:
        size.append(_money(notional))
    if qty is not None:
        size.append("qty %s" % qty)
    line = "New entry: %s %s" % (str(side_text).upper(), symbol)
    if size:
        line += " | size " + ", ".join(size)
    lines = [line]
    if price is not None:
        lines.append("Entry price: %s" % price)
    return format_message(bot_name, lines)


def format_close(bot_name, symbol, side, pnl, exit_kind="", price=None):
    kind = str(exit_kind or "").lower()
    if kind == "stop":
        title = "Stop hit: %s %s" % (str(side or "").upper(), symbol)
    elif kind == "liquidation":
        title = "Liquidation: %s %s" % (str(side or "").upper(), symbol)
    elif kind == "owner_close":
        title = "Closed by owner: %s %s" % (str(side or "").upper(), symbol)
    else:
        title = "Trade closed: %s %s" % (str(side or "").upper(), symbol)
    lines = [title, "P/L: %s" % _money(pnl)]
    if price is not None:
        lines.append("Exit price: %s" % price)
    return format_message(bot_name, lines)


def format_pause(bot_name, reason="", by="owner"):
    title = "Bot paused by scorecard" if str(by).lower() == "scorecard" else "Bot paused by owner"
    lines = [title]
    if reason:
        lines.append(str(reason)[:240])
    return format_message(bot_name, lines)


def format_kill(bot_name, reason="", kind="kill"):
    kind = str(kind or "").lower()
    if kind == "duration":
        title = "Bot killed: time up"
    elif kind == "loss_cap":
        title = "Bot killed: loss cap reached"
    elif kind == "kill_floor":
        title = "Bot killed: floor reached"
    else:
        title = "Bot killed"
    lines = [title]
    if reason:
        lines.append(str(reason)[:240])
    return format_message(bot_name, lines)


def format_pool_kill(pool_equity, high_water, drawdown_pct, limit_pct, reason=""):
    """One alert for the pool kill switch: all paper bots paused."""
    lines = [
        "Pool kill switch ON: all paper bots paused",
        "Pool equity %s is %.2f%% below its high of %s (limit %g%%)." % (
            _money(pool_equity), float(drawdown_pct or 0.0), _money(high_water), float(limit_pct or 0.0)),
    ]
    if reason:
        lines.append(str(reason)[:240])
    lines.append("Each bot keeps its own kill floor. Reset the pool kill switch from the control panel to resume.")
    return format_message("Paper pool", lines)


def format_error(bot_name, detail=""):
    lines = ["Tick failed"]
    if detail:
        lines.append(str(detail)[:300])
    return format_message(bot_name, lines)


def format_heartbeat(silence_minutes, last_ok=None, recovered=False):
    if recovered:
        lines = ["Heartbeat recovered", "Checks are running again."]
    else:
        lines = ["Heartbeat miss: no successful check for %d minutes" % int(silence_minutes)]
        if last_ok:
            lines.append("Last good check: %s" % last_ok)
    return format_message("Paper bots", lines)


def format_daily_summary(doc, now=None):
    """Daily 20:00 UTC summary from a dashboard snapshot dict."""
    doc = doc or {}
    now = now or _utcnow()
    today = _iso(now)[:10]
    pool = doc.get("pool") or {}
    pool_eq = pool.get("total")
    if pool_eq is None and isinstance(pool, dict):
        pool_eq = pool.get("equity")
    if pool_eq is None:
        pool_eq = (doc.get("total") or {}).get("pool_total")
    if pool_eq is None:
        pool_eq = (doc.get("total") or {}).get("equity")
    bots = doc.get("bots") or []
    trades_today = 0
    near = []
    lines = ["Daily summary (20:00 UTC)", "Pool equity: %s" % _money(pool_eq)]
    for b in bots:
        name = b.get("name") or b.get("id") or "Bot"
        positions = b.get("open_positions") or []
        pos_txt = ", ".join("%s %s" % (str(p.get("side", "long")).upper(), p.get("pair", "?"))
                            for p in positions) or "none"
        lines.append("%s: %s | open: %d (%s)" % (name, _money(b.get("equity")), len(positions), pos_txt))
        for t in (b.get("recent_trades") or []):
            if str(t.get("exit_time") or "")[:10] == today:
                trades_today += 1
        # Near a limit: stopped/dead/paused, close to kill floor, loss cap or drawdown limit.
        flags = []
        if b.get("kill_triggered") or b.get("dead") or b.get("stopped"):
            flags.append(b.get("stop_reason") or "stopped")
        elif b.get("paused"):
            flags.append("paused")
        dist = b.get("challenge", {}).get("distance_to_floor_pct") if isinstance(b.get("challenge"), dict) else None
        if dist is not None and float(dist) <= 10.0:
            flags.append("%.1f%% above kill floor" % float(dist))
        cap_rem = b.get("loss_cap_remaining_usd")
        cap_used = b.get("loss_cap_used_usd")
        if cap_rem is not None and cap_used is not None and float(cap_rem) + float(cap_used) > 0:
            if float(cap_rem) <= 0.2 * (float(cap_rem) + float(cap_used)):
                flags.append("loss cap %s left" % _money(cap_rem))
        dd = b.get("max_drawdown_pct")
        dd_lim = b.get("drawdown_limit_pct")
        if dd is not None and dd_lim and float(dd_lim) > 0 and float(dd) >= 0.8 * float(dd_lim):
            flags.append("drawdown %.1f%% of %.1f%% limit" % (float(dd), float(dd_lim)))
        if flags:
            near.append("%s: %s" % (name, "; ".join(flags)))
    lines.append("Trades today: %d" % trades_today)
    if near:
        lines.append("Near a limit:")
        lines.extend("  " + n for n in near)
    else:
        lines.append("Near a limit: none")
    return format_message("Paper bots", lines)


def heartbeat_check(now, dashboard_doc, state_path, store=None, url=None):
    """Check newest successful state time; send once on gap, quiet until recovery.

    Sends one miss alert after 45 minutes without a successful check, repeats
    only after 6 hours of continued silence, and sends one recovery alert when
    a successful check returns. Returns the saved state dict.
    """
    now_ts = int(now.timestamp())
    now_iso = _iso(now)
    doc = dashboard_doc or {}
    candidates = []
    for b in (doc.get("bots") or []):
        lc = b.get("last_check") if isinstance(b.get("last_check"), dict) else {}
        if lc.get("ok") and lc.get("ts"):
            try:
                candidates.append(int(lc["ts"]))
            except (TypeError, ValueError):
                pass
    if not candidates:
        hb = doc.get("heartbeat_ts")
        if hb:
            try:
                candidates.append(int(hb))
            except (TypeError, ValueError):
                pass
    latest_ok = max(candidates) if candidates else None
    st = {}
    try:
        with open(state_path, encoding="utf-8") as fh:
            st = json.load(fh) or {}
    except Exception:  # noqa: BLE001
        st = {}
    alerting = bool(st.get("alerting"))
    last_alert_ts = int(st.get("last_alert_ts") or 0)
    gap_sec = (now_ts - latest_ok) if latest_ok is not None else None
    last_ok_iso = _iso(dt.datetime.fromtimestamp(latest_ok, dt.timezone.utc)) if latest_ok else None
    sent = False
    if gap_sec is not None and gap_sec > HEARTBEAT_GAP_MINUTES * 60:
        minutes = gap_sec // 60
        if not alerting:
            msg = format_heartbeat(minutes, last_ok=last_ok_iso)
            send(msg, url=url, store=store)
            alerting = True
            last_alert_ts = now_ts
            sent = True
        elif now_ts - last_alert_ts >= HEARTBEAT_REPEAT_SECONDS:
            msg = format_heartbeat(minutes, last_ok=last_ok_iso)
            send(msg, url=url, store=store)
            last_alert_ts = now_ts
            sent = True
    elif gap_sec is not None and alerting:
        msg = format_heartbeat(gap_sec // 60, last_ok=last_ok_iso, recovered=True)
        send(msg, url=url, store=store)
        alerting = False
        last_alert_ts = now_ts
        sent = True
    out = {"checked_at": now_iso, "latest_ok_ts": latest_ok, "latest_ok_at": last_ok_iso,
           "gap_minutes": (gap_sec // 60) if gap_sec is not None else None,
           "alerting": alerting, "last_alert_ts": last_alert_ts, "sent": sent}
    try:
        os.makedirs(os.path.dirname(state_path), exist_ok=True)
        with open(state_path, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=2)
            fh.write("\n")
    except Exception:  # noqa: BLE001
        pass
    return out
