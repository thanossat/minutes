import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import stake_lowodds_scan as scan
import stake_paper as sp

HERE = os.path.dirname(__file__)

class FakeClient:
    def __init__(self, fixtures): self.f, self.calls = fixtures, 0
    def q(self, query, variables=None):
        self.calls += 1
        return {"slugFixture": self.f.get(variables["fixture"])}

def row(market, sel, spec="", home="Home FC", away="Away FC"):
    return {"market": market, "selection": sel, "specifiers": spec, "home": home, "away": away}

class Resolve(unittest.TestCase):
    def test_winner(self):
        self.assertEqual(sp.resolve(row("Winner / Winner", "Home FC"), 2, 1)[0], "win")
        self.assertEqual(sp.resolve(row("Winner / Winner", "Away FC"), 2, 1)[0], "loss")
    def test_1x2_draw(self):
        self.assertEqual(sp.resolve(row("1x2 / 1x2", "draw"), 1, 1)[0], "win")
        self.assertEqual(sp.resolve(row("1x2 / 1x2", "Home FC"), 1, 1)[0], "loss")
    def test_dnb_push(self):
        self.assertEqual(sp.resolve(row("Draw No Bet", "Home FC"), 0, 0)[0], "void")
    def test_total(self):
        self.assertEqual(sp.resolve(row("Total / Total", "Over 0.5", "total=0.5"), 1, 0)[0], "win")
        self.assertEqual(sp.resolve(row("Total / Total", "Over 0.5", "total=0.5"), 0, 0)[0], "loss")
        self.assertEqual(sp.resolve(row("Total", "Under 2", "total=2"), 1, 1)[0], "void")
    def test_double_chance(self):
        self.assertEqual(sp.resolve(row("Double chance", "Home FC or draw"), 1, 1)[0], "win")
        self.assertEqual(sp.resolve(row("Double chance", "Home FC or draw"), 0, 1)[0], "loss")
    def test_subperiod_review(self):
        self.assertEqual(sp.resolve(row("1st half - total", "Over 0.5", "total=0.5"), 1, 0)[0], "review")

class Flow(unittest.TestCase):
    def test_record_settle_report(self):
        d = tempfile.mkdtemp()
        conn = sp.db(os.path.join(d, "t.db"))
        with open(os.path.join(HERE, "mock_tournament.json"), encoding="utf-8") as f:
            data = json.load(f)["data"]
        picks = scan.dedupe(scan.picks_from_tournament(data, 1.01, 1.05, False))
        self.assertEqual(sp.record(picks, conn), 2)
        self.assertEqual(sp.record(picks, conn), 0)   # dedupe στη βάση
        fx = {
          "123-big-fav-qualifier": {"slug": "123-big-fav-qualifier", "status": "ended",
              "eventStatus": {"matchStatus": "ended", "homeScore": 2, "awayScore": 0}},
          "124-a-b": {"slug": "124-a-b", "status": "live",
              "eventStatus": {"matchStatus": "3rd_set", "homeScore": 1, "awayScore": 1}},
        }
        st = sp.settle(FakeClient(fx), conn, min_age_hours=0)
        self.assertEqual(st["win"], 1); self.assertEqual(st["still_pending"], 1)
        r = {x["fixture_slug"]: x["result"] for x in conn.execute("SELECT * FROM picks")}
        self.assertEqual(r, {"123-big-fav-qualifier": "win", "124-a-b": "pending"})
        sp.report(conn, ("sport", "band"))

    def test_future_fixture_not_queried(self):
        d = tempfile.mkdtemp()
        conn = sp.db(os.path.join(d, "t.db"))
        with open(os.path.join(HERE, "mock_tournament.json"), encoding="utf-8") as f:
            data = json.load(f)["data"]
        picks = scan.picks_from_tournament(data, 1.01, 1.05, False)
        for p in picks: p.start_time = "Thu, 31 Dec 2099 12:00:00 GMT"
        sp.record(picks, conn)
        c = FakeClient({})
        sp.settle(c, conn, min_age_hours=0)
        self.assertEqual(c.calls, 0)

if __name__ == "__main__":
    unittest.main(verbosity=2)
