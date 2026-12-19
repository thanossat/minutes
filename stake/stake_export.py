#!/usr/bin/env python3
"""
stake_export.py — γράφει το stake/data.json για τη σελίδα stake/index.html του dashboard.

  python3 stake/stake_export.py --db ~/stake_data/stake_paper.db --out stake/data.json [--days 90]

Δομή:
  meta     : ώρα παραγωγής, ημερομηνία σάρωσης, πλήθος
  config   : εύρος αποδόσεων, πολλαπλασιαστής VIP
  today    : οι επιλογές της σημερινής ημέρας (ώρα Ελλάδος), φθηνότερος όγκος πρώτα
  results  : όλες οι επιλογές των τελευταίων --days ημερών (κλεισμένες και ανοιχτές)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
import sys
from zoneinfo import ZoneInfo

ATH = ZoneInfo("Europe/Athens")
FIELDS = ["first_seen", "sport", "category", "tournament", "fixture", "fixture_url", "start_time",
          "live", "score_at_pick", "market", "specifiers", "selection", "odds", "market_overround",
          "fair_p", "stake_p", "cost_pct", "result", "final_score", "settle_note"]


def athens(iso_or_rfc: str | None):
    if not iso_or_rfc:
        return None
    s = iso_or_rfc
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%a, %d %b %Y %H:%M:%S %Z"):
        try:
            t = dt.datetime.strptime(s, fmt)
            if t.tzinfo is None:
                t = t.replace(tzinfo=dt.timezone.utc)
            return t.astimezone(ATH)
        except ValueError:
            pass
    try:
        t = dt.datetime.fromisoformat(s)
        return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).astimezone(ATH)
    except ValueError:
        return None


def row_out(r) -> dict:
    d = {k: r[k] for k in FIELDS}
    seen, ko = athens(r["first_seen"]), athens(r["start_time"])
    d["date"] = seen.strftime("%Y-%m-%d") if seen else None
    d["seen"] = seen.strftime("%H:%M") if seen else None
    d["kickoff"] = ko.strftime("%Y-%m-%d %H:%M") if ko else None
    d["live"] = bool(r["live"])
    for k in ("fair_p", "stake_p", "market_overround", "cost_pct"):
        if d[k] is not None:
            d[k] = round(float(d[k]), 4)
    return d


def build(db_path: str, days: int, min_odds: float, max_odds: float) -> dict:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    now = dt.datetime.now(ATH)
    since = (now - dt.timedelta(days=days)).astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    rows = [row_out(r) for r in conn.execute(
        "SELECT * FROM picks WHERE first_seen >= ? ORDER BY first_seen", (since,))]
    today = now.strftime("%Y-%m-%d")
    today_rows = sorted([r for r in rows if r["date"] == today], key=lambda r: (r["cost_pct"] or 9, r["odds"]))
    last = max((r["first_seen"] for r in rows), default=None)
    return {
        "meta": {
            "generated_at": now.isoformat(timespec="seconds"),
            "date": today,
            "last_scan": athens(last).strftime("%H:%M") if last else None,
            "today_count": len(today_rows),
            "total": len(rows),
        },
        "config": {"odds_range": [min_odds, max_odds], "vip_mult": 3, "unit": 1},
        "today": today_rows,
        "results": [r for r in rows if r["date"] != today or r["result"] != "pending"],
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.environ.get("STAKE_PAPER_DB", "stake_paper.db"))
    ap.add_argument("--out", default="data.json")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--min-odds", type=float, default=1.01)
    ap.add_argument("--max-odds", type=float, default=1.05)
    a = ap.parse_args(argv)
    if not os.path.exists(a.db):
        print(f"δεν υπάρχει βάση: {a.db}", file=sys.stderr)
        return 2
    data = build(a.db, a.days, a.min_odds, a.max_odds)
    tmp = a.out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, a.out)
    print(f"[export] {a.out}: σήμερα {data['meta']['today_count']}, σύνολο {data['meta']['total']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
