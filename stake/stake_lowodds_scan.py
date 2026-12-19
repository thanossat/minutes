#!/usr/bin/env python3
"""
stake_lowodds_scan.py — βρίσκει επιλογές με πολύ χαμηλές αποδόσεις (π.χ. 1.01–1.05)
σε όλα τα αθλήματα της Stake, για στρατηγική «όγκου» (VIP progress).

Μόνο ανάγνωση δημόσιων αποδόσεων. ΔΕΝ ποντάρει, ΔΕΝ κάνει login.

Πηγή: το δημόσιο GraphQL API του site (https://stake.com/_api/graphql).
Τα queries είναι λεπτές εκδοχές των SportIndex / TournamentIndex που χρησιμοποιεί
το ίδιο το site (ανακατασκευάστηκαν από το JS bundle, Δεκ 2026).

Χρήση:
  python3 stake_lowodds_scan.py                       # όλα τα αθλήματα, 1.01–1.05
  python3 stake_lowodds_scan.py --sports tennis basketball --max-odds 1.03
  python3 stake_lowodds_scan.py --live-only
  python3 stake_lowodds_scan.py --mock tests/mock_tournament.json   # offline δοκιμή

Έξοδος: πίνακας στην κονσόλα + CSV/JSON στο --out-dir.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
from dataclasses import dataclass, asdict, field

import requests

API = "https://stake.com/_api/graphql"
UA = ("Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# Πολλαπλασιαστής VIP για αθλητικά (κατά τρίτες πηγές· επιβεβαίωσε στους όρους).
VIP_SPORTS_MULT = 3.0

# ---------------------------------------------------------------- queries ---

Q_SPORTS = """
query ScanSports {
  sports: sportList(type: active, sportType: sport, limit: 100) { id name slug }
}"""

Q_SPORT_TOURNAMENTS = """
query ScanSportTournaments($sport: String!, $type: SportSearchEnum = active) {
  slugSport(sport: $sport) {
    id name
    categoryList(type: $type, limit: 200) {
      slug name countryCode
      tournamentList(type: $type, limit: 200) {
        slug name fixtureCount(type: $type)
      }
    }
  }
}"""

Q_TOURNAMENT = """
query ScanTournament($sport: String!, $category: String!, $tournament: String!,
                     $group: String!, $limit: Int = 50, $marketLimit: Int = 10) {
  slugTournament(sport: $sport, category: $category, tournament: $tournament) {
    name slug
    category { name slug sport { slug name } }
    fixtureList(type: active, limit: $limit) {
      id slug name status
      data { ... on SportFixtureDataMatch { startTime competitors { name } } }
      eventStatus {
        ... on SportFixtureEventStatusData { matchStatus homeScore awayScore }
      }
      groups(groups: [$group], status: [active]) {
        name
        templates(limit: 20, includeEmpty: false) {
          name
          markets(limit: $marketLimit) {
            id name status specifiers
            outcomes { id name active playable odds probabilities }
          }
        }
      }
    }
  }
}"""

# ------------------------------------------------------------------ model ---


@dataclass
class Pick:
    sport: str
    category: str
    tournament: str
    fixture: str
    fixture_slug: str
    home: str
    away: str
    fixture_url: str
    start_time: str
    live: bool
    score: str
    market: str
    specifiers: str
    selection: str
    odds: float
    market_overround: float      # Σ(1/odds) της αγοράς, π.χ. 1.045 = 4.5% περιθώριο
    fair_p: float                # devig με μέθοδο power (ρεαλιστικότερη για φαβορί)
    fair_p_prop: float           # devig αναλογικό (απαισιόδοξο για φαβορί)
    stake_p: float | None        # το πεδίο "probabilities" του API, αν υπάρχει
    breakeven_p: float           # 1/odds
    cost_pct: float              # αναμενόμενο κόστος % ανά πόνταρισμα = 1 - p*odds
                                 # (p = stake_p αν υπάρχει, αλλιώς fair_p)
    cost_per_1k_vip: float       # αναμενόμενο κόστος για 1.000 μονάδες VIP wager
    wins_to_cover_loss: float    # πόσες νίκες σβήνει μία ήττα
    scanned_at: str = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))


# ----------------------------------------------------------------- client ---

class StakeClient:
    def __init__(self, delay: float = 0.6, proxy: str | None = None, timeout: int = 25,
                 cookie: str | None = None):
        self.s = requests.Session()
        self.s.headers.update({
            "content-type": "application/json",
            "accept": "application/json",
            "x-language": "en",
            "origin": "https://stake.com",
            "referer": "https://stake.com/sports/home",
            "user-agent": UA,
        })
        if cookie:  # π.χ. cf_clearance από το cookie_refresh.py του Pi
            self.s.headers["cookie"] = cookie
        if proxy:
            self.s.proxies = {"http": proxy, "https": proxy}
        self.delay = delay
        self.timeout = timeout
        self.calls = 0

    def q(self, query: str, variables: dict | None = None, retries: int = 3) -> dict:
        for attempt in range(1, retries + 1):
            time.sleep(self.delay)
            self.calls += 1
            try:
                r = self.s.post(API, json={"query": query, "variables": variables or {}},
                                timeout=self.timeout)
            except requests.RequestException as e:
                err = f"network: {e}"
            else:
                ctype = r.headers.get("content-type", "")
                if r.status_code == 200 and "json" in ctype:
                    body = r.json()
                    if body.get("errors") and not body.get("data"):
                        raise RuntimeError(f"GraphQL errors: {body['errors'][:2]}")
                    return body.get("data") or {}
                snippet = r.text[:200].replace("\n", " ")
                if "ip-blocked" in r.text or "Stake under Maintenance" in r.text:
                    raise RuntimeError("Η Stake μπλοκάρει αυτή την IP (geo-block). "
                                       "Έλεγξε ότι το VPN είναι ενεργό.")
                err = f"HTTP {r.status_code} ({ctype}): {snippet}"
            if attempt < retries:
                time.sleep(2 * attempt)
        raise RuntimeError(err)


# --------------------------------------------------------------- analysis ---

def power_devig(odds_list: list[float]) -> list[float]:
    """Βρίσκει k ώστε Σ(1/o)^k = 1. Ρίχνει το περιθώριο κυρίως στα αουτσάιντερ."""
    imp = [1.0 / o for o in odds_list]
    if sum(imp) <= 1.0:
        return [x / sum(imp) for x in imp]
    lo, hi = 1.0, 10.0
    for _ in range(80):
        k = (lo + hi) / 2
        if sum(x ** k for x in imp) > 1.0:
            lo = k
        else:
            hi = k
    return [x ** ((lo + hi) / 2) for x in imp]


def market_picks(sport, category, tournament, fx, group_tpl, market, lo, hi):
    outs = [o for o in market.get("outcomes") or [] if o.get("odds")]
    live_outs = [o for o in outs if o.get("active") and o.get("playable")]
    if len(outs) < 2 or not live_outs or market.get("status") not in (None, "active"):
        return []
    overround = sum(1.0 / float(o["odds"]) for o in outs)
    pw = dict(zip([o["id"] for o in outs], power_devig([float(o["odds"]) for o in outs])))
    data = fx.get("data") or {}
    ev = fx.get("eventStatus") or {}
    live = fx.get("status") == "live" or (ev.get("matchStatus") not in (None, "", "not_started"))
    score = (f'{ev.get("homeScore")}-{ev.get("awayScore")}'
             if ev.get("homeScore") is not None else "")
    names = [c["name"] for c in (data.get("competitors") or [])]
    comp = " v ".join(names) or fx.get("name", "")
    res = []
    for o in live_outs:
        odds = float(o["odds"])
        if not (lo <= odds <= hi):
            continue
        fair_prop = (1.0 / odds) / overround
        fair = pw[o["id"]]
        sp = o.get("probabilities")
        try:
            sp = float(sp) if sp is not None else None
        except (TypeError, ValueError):
            sp = None
        p_use = sp if (sp is not None and 0 < sp < 1) else fair
        cost = 1.0 - p_use * odds
        res.append(Pick(
            sport=sport, category=category, tournament=tournament,
            fixture=comp,
            fixture_slug=fx.get("slug") or "",
            home=names[0] if len(names) > 0 else "",
            away=names[1] if len(names) > 1 else "",
            fixture_url=f'https://stake.com/sports/{sport}/{category}/{tournament}/{fx.get("slug") or fx.get("id","")}',
            start_time=data.get("startTime", "") or "",
            live=bool(live), score=score,
            market=f'{group_tpl} / {market.get("name","")}'.strip(" /"),
            specifiers=market.get("specifiers") or "",
            selection=o.get("name", ""),
            odds=odds,
            market_overround=round(overround, 4),
            fair_p=round(fair, 4),
            fair_p_prop=round(fair_prop, 4),
            stake_p=sp,
            breakeven_p=round(1.0 / odds, 4),
            cost_pct=round(100 * cost, 3),
            cost_per_1k_vip=round(1000.0 / VIP_SPORTS_MULT * cost, 2),
            wins_to_cover_loss=round(1.0 / (odds - 1.0), 1),
        ))
    return res


def picks_from_tournament(data: dict, lo: float, hi: float, live_only: bool):
    t = (data or {}).get("slugTournament") or {}
    cat = t.get("category") or {}
    sport = (cat.get("sport") or {}).get("slug", "")
    out = []
    for fx in t.get("fixtureList") or []:
        for g in fx.get("groups") or []:
            for tpl in g.get("templates") or []:
                for m in tpl.get("markets") or []:
                    out += market_picks(sport, cat.get("slug", ""), t.get("slug", ""),
                                        fx, tpl.get("name", ""), m, lo, hi)
    if live_only:
        out = [p for p in out if p.live]
    return out


# ------------------------------------------------------------------- scan ---

def scan(client: StakeClient, sports: list[str] | None, groups: list[str], lo: float, hi: float,
         live_only: bool, max_tournaments: int, log=print):
    if not sports:
        sports = [s["slug"] for s in client.q(Q_SPORTS).get("sports", [])]
        log(f"[sports] {len(sports)}: {', '.join(sports)}")
    allp: list[Pick] = []
    for sp in sports:
        try:
            d = client.q(Q_SPORT_TOURNAMENTS, {"sport": sp, "type": "live" if live_only else "active"})
        except RuntimeError as e:
            log(f"[{sp}] skip: {e}")
            continue
        tours = []
        for c in ((d.get("slugSport") or {}).get("categoryList") or []):
            for t in c.get("tournamentList") or []:
                if (t.get("fixtureCount") or 0) > 0:
                    tours.append((c["slug"], t["slug"], t.get("fixtureCount") or 0))
        tours.sort(key=lambda x: -x[2])
        tours = tours[:max_tournaments]
        log(f"[{sp}] {len(tours)} τουρνουά")
        n_sp = 0
        for cat, tour, _ in tours:
            for g in groups:
                try:
                    td = client.q(Q_TOURNAMENT, {"sport": sp, "category": cat, "tournament": tour,
                                                 "group": g})
                except RuntimeError as e:
                    log(f"  [{sp}/{cat}/{tour}/{g}] skip: {e}")
                    continue
                ps = picks_from_tournament(td, lo, hi, live_only)
                n_sp += len(ps)
                allp += ps
        log(f"[{sp}] επιλογές στο εύρος: {n_sp}")
    return allp


def dedupe(picks: list[Pick]) -> list[Pick]:
    seen, out = set(), []
    for p in picks:
        k = (p.fixture_url, p.market, p.specifiers, p.selection)
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def write_outputs(picks: list[Pick], out_dir: str) -> tuple[str, str]:
    os.makedirs(out_dir, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    jp = os.path.join(out_dir, f"stake_lowodds_{stamp}.json")
    cp = os.path.join(out_dir, f"stake_lowodds_{stamp}.csv")
    rows = [asdict(p) for p in picks]
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    with open(cp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else list(Pick.__dataclass_fields__))
        w.writeheader()
        w.writerows(rows)
    return jp, cp


def print_table(picks: list[Pick], top: int):
    if not picks:
        print("Καμία επιλογή στο εύρος.")
        return
    print(f"\n{'odds':>5} {'κόστος%':>7} {'€/1k VIP':>8} {'margin':>6}  {'L/W':>3}  "
          f"{'sport':<11} fixture · market · selection")
    for p in picks[:top]:
        flag = "LIVE " + p.score if p.live else (p.start_time[5:16].replace("T", " ") if p.start_time else "")
        print(f"{p.odds:>5.2f} {p.cost_pct:>7.2f} {p.cost_per_1k_vip:>8.2f} "
              f"{100*(p.market_overround-1):>5.1f}%  {p.wins_to_cover_loss:>3.0f}  "
              f"{p.sport:<11} {p.fixture[:40]} · {p.market[:28]} {p.specifiers} · {p.selection} [{flag}]")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sports", nargs="*", help="slugs, π.χ. tennis basketball soccer (default: όλα)")
    ap.add_argument("--groups", nargs="*", default=["main"],
                    help="ομάδες αγορών του site (default: main)")
    ap.add_argument("--min-odds", type=float, default=1.01)
    ap.add_argument("--max-odds", type=float, default=1.05)
    ap.add_argument("--max-margin", type=float, default=None,
                    help="κράτα μόνο αγορές με περιθώριο ≤ X%% (π.χ. 3)")
    ap.add_argument("--live-only", action="store_true")
    ap.add_argument("--max-tournaments", type=int, default=60, help="ανά άθλημα")
    ap.add_argument("--delay", type=float, default=0.6, help="δευτ. μεταξύ κλήσεων")
    ap.add_argument("--proxy", default=os.environ.get("STAKE_PROXY"),
                    help="π.χ. socks5h://127.0.0.1:1080 (ή env STAKE_PROXY)")
    ap.add_argument("--cookie", default=os.environ.get("STAKE_COOKIE"),
                    help="προαιρετικό Cookie header (π.χ. cf_clearance=...)")
    ap.add_argument("--out-dir", default="out")
    ap.add_argument("--top", type=int, default=60)
    ap.add_argument("--mock", help="offline: JSON απάντηση ScanTournament για δοκιμή parsing")
    a = ap.parse_args(argv)

    if a.mock:
        with open(a.mock, encoding="utf-8") as f:
            picks = picks_from_tournament(json.load(f).get("data", {}), a.min_odds, a.max_odds, a.live_only)
        calls = 0
    else:
        c = StakeClient(delay=a.delay, proxy=a.proxy, cookie=a.cookie)
        try:
            picks = scan(c, a.sports, a.groups, a.min_odds, a.max_odds, a.live_only, a.max_tournaments)
        except RuntimeError as e:
            print(f"ΣΦΑΛΜΑ: {e}", file=sys.stderr)
            return 2
        calls = c.calls

    picks = dedupe(picks)
    if a.max_margin is not None:
        picks = [p for p in picks if 100 * (p.market_overround - 1) <= a.max_margin]
    # φθηνότερος όγκος πρώτα, μετά χαμηλότερη απόδοση
    picks.sort(key=lambda p: (p.cost_pct, p.odds))
    print_table(picks, a.top)
    jp, cp = write_outputs(picks, a.out_dir)
    print(f"\n{len(picks)} επιλογές · {calls} κλήσεις API · {jp} · {cp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
