#!/usr/bin/env python3
"""
stake_paper.py — paper καταγραφή και settlement των επιλογών του stake_lowodds_scan.py.

Κανένα πραγματικό πόνταρισμα. Σκοπός: να μετρηθεί το πραγματικό hit rate και το
πραγματικό κόστος όγκου ανά άθλημα, αγορά και ζώνη απόδοσης, πριν μπει χρήμα.

  python3 stake_paper.py record  [ορίσματα του scanner...]   # σκανάρει και καταγράφει
  python3 stake_paper.py settle                               # κλείνει όσα τελείωσαν
  python3 stake_paper.py report                               # σύνοψη ανά άθλημα/αγορά/απόδοση

Αποθήκευση: SQLite (default stake_paper.db, ή env STAKE_PAPER_DB).
Κάθε (αγώνας, αγορά, επιλογή) καταγράφεται μία φορά, με την πρώτη απόδοση που είδαμε.
Paper πόνταρισμα: 1 μονάδα ανά επιλογή.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sqlite3
import sys
from dataclasses import asdict

import stake_lowodds_scan as scan

DB = os.environ.get("STAKE_PAPER_DB", "stake_paper.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS picks (
  id INTEGER PRIMARY KEY,
  key TEXT UNIQUE,
  first_seen TEXT, sport TEXT, category TEXT, tournament TEXT,
  fixture TEXT, fixture_slug TEXT, home TEXT, away TEXT, fixture_url TEXT,
  start_time TEXT, live INTEGER, score_at_pick TEXT,
  market TEXT, specifiers TEXT, selection TEXT,
  odds REAL, market_overround REAL, fair_p REAL, fair_p_prop REAL, stake_p REAL,
  cost_pct REAL,
  result TEXT DEFAULT 'pending',      -- pending | win | loss | void | review
  final_score TEXT, settled_at TEXT, settle_note TEXT, settle_attempts INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS picks_result ON picks(result);
"""

Q_FIXTURE = """
query ScanFixtureResult($fixture: String!) {
  slugFixture(fixture: $fixture) {
    slug status
    data { ... on SportFixtureDataMatch { startTime competitors { name } } }
    eventStatus {
      ... on SportFixtureEventStatusData {
        matchStatus homeScore awayScore
        periodScores { homeScore awayScore matchStatus }
      }
    }
  }
}"""

ENDED = {"ended", "closed", "finished", "aet", "ap", "after_penalties", "after_overtime",
         "ended_after_overtime", "ended_after_penalties"}
VOIDED = {"cancelled", "canceled", "abandoned", "postponed", "retired", "walkover", "interrupted"}


def db(path=DB):
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


# ---------------------------------------------------------------- record ---

def record(picks, conn) -> int:
    n = 0
    for p in picks:
        d = asdict(p)
        key = "|".join([d["fixture_slug"] or d["fixture_url"], d["market"], d["specifiers"], d["selection"]])
        cur = conn.execute(
            """INSERT OR IGNORE INTO picks (key, first_seen, sport, category, tournament, fixture,
               fixture_slug, home, away, fixture_url, start_time, live, score_at_pick, market,
               specifiers, selection, odds, market_overround, fair_p, fair_p_prop, stake_p, cost_pct)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (key, d["scanned_at"], d["sport"], d["category"], d["tournament"], d["fixture"],
             d["fixture_slug"], d["home"], d["away"], d["fixture_url"], d["start_time"],
             int(d["live"]), d["score"], d["market"], d["specifiers"], d["selection"], d["odds"],
             d["market_overround"], d["fair_p"], d["fair_p_prop"], d["stake_p"], d["cost_pct"]))
        n += cur.rowcount
    conn.commit()
    return n


# ---------------------------------------------------------------- settle ---

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _spec(specifiers: str, name: str):
    m = re.search(rf"(?:^|[|&;,]){name}=([-\d.]+)", specifiers or "")
    return float(m.group(1)) if m else None


def resolve(row, hs: int, as_: int):
    """Επιστρέφει (result, note). result ∈ win/loss/void/review.
    Μόνο απλές αγορές πλήρους αγώνα· οτιδήποτε άλλο → review (χειροκίνητος έλεγχος)."""
    m, sel = _norm(row["market"]), _norm(row["selection"])
    home, away = _norm(row["home"]), _norm(row["away"])
    if any(w in m for w in ("half", "quarter", "period", "set ", "inning", "map", "corner",
                            "card", "player", "game ", "frame", "1st", "2nd", "3rd")):
        return "review", "αγορά υποπεριόδου/ειδική"

    # Over/Under σε σύνολο
    if "total" in m or "over under" in m:
        line = _spec(row["specifiers"], "total")
        if line is None:
            return "review", "χωρίς γραμμή total"
        tot = hs + as_
        if sel.startswith("over"):
            side = 1
        elif sel.startswith("under"):
            side = -1
        else:
            return "review", "άγνωστη επιλογή total"
        if "home" in m or (home and home in m):
            tot = hs
        elif "away" in m or (away and away in m):
            tot = as_
        if tot == line:
            return "void", "push"
        return ("win" if (tot - line) * side > 0 else "loss"), f"σύνολο {tot} vs {line}"

    # Double chance
    if "double chance" in m:
        outcome = "home" if hs > as_ else "away" if as_ > hs else "draw"
        parts = set()
        if home and home in sel: parts.add("home")
        if away and away in sel: parts.add("away")
        if "draw" in sel: parts.add("draw")
        if len(parts) != 2:
            return "review", "δεν αναγνωρίστηκε η επιλογή double chance"
        return ("win" if outcome in parts else "loss"), f"αποτέλεσμα {outcome}"

    # Νικητής / 1X2 / moneyline / draw no bet
    if any(w in m for w in ("winner", "1x2", "match result", "moneyline", "draw no bet", "full time")):
        if sel == "draw":
            return ("win" if hs == as_ else "loss"), "ισοπαλία;"
        if home and sel == home:
            mine, other = hs, as_
        elif away and sel == away:
            mine, other = as_, hs
        else:
            return "review", "η επιλογή δεν ταιριάζει με ομάδα"
        if mine == other:
            return ("void", "DNB ισοπαλία") if "draw no bet" in m else ("loss", "ισοπαλία")
        return ("win" if mine > other else "loss"), f"σκορ {hs}-{as_}"

    return "review", "μη υποστηριζόμενη αγορά"


def settle(client, conn, min_age_hours: float = 2.0, max_calls: int = 300, log=print) -> dict:
    now = dt.datetime.now(dt.timezone.utc)
    rows = conn.execute("SELECT * FROM picks WHERE result='pending' ORDER BY start_time").fetchall()
    by_fx: dict[str, list] = {}
    for r in rows:
        by_fx.setdefault(r["fixture_slug"], []).append(r)
    stats = {"fixtures": 0, "win": 0, "loss": 0, "void": 0, "review": 0, "still_pending": 0}
    for slug, group in by_fx.items():
        if not slug:
            continue
        st = _parse_time(group[0]["start_time"])
        if st and (now - st).total_seconds() < min_age_hours * 3600:
            continue
        if client.calls >= max_calls:
            log("[settle] όριο κλήσεων")
            break
        try:
            d = client.q(Q_FIXTURE, {"fixture": slug}).get("slugFixture")
        except RuntimeError as e:
            log(f"[settle] {slug}: {e}")
            continue
        stats["fixtures"] += 1
        ev = (d or {}).get("eventStatus") or {}
        status = _norm((d or {}).get("status")).replace(" ", "_")
        ms = _norm(ev.get("matchStatus")).replace(" ", "_")
        ids = [r["id"] for r in group]
        if d is None or status in VOIDED or ms in VOIDED:
            # ο αγώνας εξαφανίστηκε ή ακυρώθηκε: χειροκίνητος έλεγχος (οι κανόνες void διαφέρουν)
            note = "fixture not found" if d is None else f"status={status} match={ms}"
            _mark(conn, ids, "review", None, note)
            stats["review"] += len(ids)
            continue
        if not (status in ENDED or ms in ENDED or ms.startswith("ended")):
            conn.executemany("UPDATE picks SET settle_attempts=settle_attempts+1 WHERE id=?", [(i,) for i in ids])
            stats["still_pending"] += len(ids)
            continue
        hs, as_ = ev.get("homeScore"), ev.get("awayScore")
        if hs is None or as_ is None:
            _mark(conn, ids, "review", None, f"χωρίς σκορ ({status}/{ms})")
            stats["review"] += len(ids)
            continue
        for r in group:
            res, note = resolve(r, int(hs), int(as_))
            _mark(conn, [r["id"]], res, f"{hs}-{as_}", note)
            stats[res] += 1
    conn.commit()
    return stats


def _mark(conn, ids, result, score, note):
    t = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    conn.executemany("UPDATE picks SET result=?, final_score=?, settled_at=?, settle_note=?, "
                     "settle_attempts=settle_attempts+1 WHERE id=?",
                     [(result, score, t, note, i) for i in ids])


def _parse_time(s):
    if not s:
        return None
    for fmt in ("%a, %d %b %Y %H:%M:%S %Z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            t = dt.datetime.strptime(s.replace("Z", "+0000") if "T" in s else s, fmt)
            return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            pass
    return None


# ---------------------------------------------------------------- report ---

def band(o: float) -> str:
    return "1.01" if o <= 1.01 else "1.02" if o <= 1.02 else "1.03" if o <= 1.03 else "1.04-1.05" if o <= 1.05 else ">1.05"


def report(conn, by=("sport",), min_n: int = 1):
    rows = conn.execute("SELECT * FROM picks").fetchall()
    tot = {"pending": 0, "review": 0}
    agg: dict[tuple, dict] = {}
    for r in rows:
        if r["result"] in ("pending", "review"):
            tot[r["result"]] += 1
            continue
        k = tuple(band(r["odds"]) if f == "band" else r[f] for f in by)
        a = agg.setdefault(k, {"n": 0, "w": 0, "l": 0, "v": 0, "pnl": 0.0, "exp": 0.0, "be": 0.0})
        a["n"] += 1
        if r["result"] == "win":
            a["w"] += 1; a["pnl"] += r["odds"] - 1
        elif r["result"] == "loss":
            a["l"] += 1; a["pnl"] -= 1
        else:
            a["v"] += 1
        if r["result"] != "void":
            a["exp"] += (r["stake_p"] or r["fair_p"] or 0)
            a["be"] += 1 / r["odds"]
    print(f"pending={tot['pending']}  review={tot['review']}  settled={sum(a['n'] for a in agg.values())}")
    print(f"\n{' / '.join(by):<38} {'n':>5} {'W-L-V':>11} {'hit%':>6} {'need%':>6} {'exp%':>6} {'P&L u':>7} {'ROI%':>6} {'VIP u':>7}")
    for k, a in sorted(agg.items(), key=lambda kv: -kv[1]["n"]):
        if a["n"] < min_n:
            continue
        dec = a["w"] + a["l"]
        hit = 100 * a["w"] / dec if dec else 0
        need = 100 * a["be"] / dec if dec else 0
        exp = 100 * a["exp"] / dec if dec else 0
        print(f"{' / '.join(map(str, k))[:38]:<38} {a['n']:>5} {a['w']:>4}-{a['l']}-{a['v']:<4} "
              f"{hit:>6.2f} {need:>6.2f} {exp:>6.2f} {a['pnl']:>7.2f} {100*a['pnl']/dec if dec else 0:>6.2f} "
              f"{dec*scan.VIP_SPORTS_MULT:>7.0f}")
    print("\nhit% = πραγματικό ποσοστό · need% = απαιτούμενο για μηδενικό P&L · exp% = αναμενόμενο από την αγορά\n"
          "P&L σε μονάδες (1 μονάδα/επιλογή) · VIP u = μονάδες VIP wager (3x)")


# ------------------------------------------------------------------ main ---

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("record", "settle", "report"):
        print(__doc__)
        return 1
    cmd, rest = argv[0], argv[1:]
    conn = db()
    if cmd == "record":
        ap = argparse.ArgumentParser(prog="stake_paper.py record")
        ap.add_argument("--sports", nargs="*")
        ap.add_argument("--groups", nargs="*", default=["main"])
        ap.add_argument("--min-odds", type=float, default=1.01)
        ap.add_argument("--max-odds", type=float, default=1.05)
        ap.add_argument("--live-only", action="store_true")
        ap.add_argument("--max-tournaments", type=int, default=60)
        ap.add_argument("--delay", type=float, default=0.6)
        ap.add_argument("--proxy", default=os.environ.get("STAKE_PROXY"))
        ap.add_argument("--cookie", default=os.environ.get("STAKE_COOKIE"))
        ap.add_argument("--mock")
        a = ap.parse_args(rest)
        if a.mock:
            import json
            with open(a.mock, encoding="utf-8") as f:
                picks = scan.picks_from_tournament(json.load(f)["data"], a.min_odds, a.max_odds, a.live_only)
        else:
            c = scan.StakeClient(delay=a.delay, proxy=a.proxy, cookie=a.cookie)
            try:
                picks = scan.scan(c, a.sports, a.groups, a.min_odds, a.max_odds, a.live_only, a.max_tournaments)
            except RuntimeError as e:
                print(f"ΣΦΑΛΜΑ: {e}", file=sys.stderr)
                return 2
        picks = scan.dedupe(picks)
        print(f"[record] {len(picks)} επιλογές, νέες: {record(picks, conn)}")
    elif cmd == "settle":
        ap = argparse.ArgumentParser(prog="stake_paper.py settle")
        ap.add_argument("--min-age-hours", type=float, default=2.0)
        ap.add_argument("--max-calls", type=int, default=300)
        ap.add_argument("--proxy", default=os.environ.get("STAKE_PROXY"))
        ap.add_argument("--cookie", default=os.environ.get("STAKE_COOKIE"))
        a = ap.parse_args(rest)
        c = scan.StakeClient(proxy=a.proxy, cookie=a.cookie)
        print(f"[settle] {settle(c, conn, a.min_age_hours, a.max_calls)}  κλήσεις={c.calls}")
    else:
        ap = argparse.ArgumentParser(prog="stake_paper.py report")
        ap.add_argument("--by", nargs="*", default=["sport"],
                        help="πεδία: sport market band tournament live")
        ap.add_argument("--min-n", type=int, default=1)
        a = ap.parse_args(rest)
        report(conn, tuple(a.by), a.min_n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
