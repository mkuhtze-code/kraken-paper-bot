"""Heartbeat check: alert once when no successful bot check ran for 45 minutes.

Reads docs/data/dashboard.json, keeps state in data/heartbeat.json, and sends
through notify.py using the NOTIFY_WEBHOOK_URL secret. Never raises.
"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import notify  # noqa: E402


def main():
    now = dt.datetime.now(dt.timezone.utc)
    dash_path = os.path.join(ROOT, "docs", "data", "dashboard.json")
    try:
        with open(dash_path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except Exception:  # noqa: BLE001 - missing dashboard is treated as no good check
        doc = {}
    state_path = os.path.join(ROOT, "data", "heartbeat.json")
    store = os.path.join(ROOT, "data", "alerts.json")
    res = notify.heartbeat_check(now, doc, state_path, store=store)
    print(json.dumps(res, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
