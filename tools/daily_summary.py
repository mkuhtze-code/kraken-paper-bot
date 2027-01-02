"""Daily 20:00 UTC summary alert from docs/data/dashboard.json."""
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
    except Exception:  # noqa: BLE001
        doc = {}
    msg = notify.format_daily_summary(doc, now)
    ok = notify.send(msg, store=os.path.join(ROOT, "data", "alerts.json"))
    print(("sent" if ok else "not sent") + "\n" + msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
