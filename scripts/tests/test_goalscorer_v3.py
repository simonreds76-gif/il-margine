import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import goalscorer_v3 as L


def match(mid, date, hg=1, ag=0, lines=(1.6, 1.1)):
    def side(tid, score, base):
        roles = ["GK", "CB", "CB", "FB", "FB", "DM", "CM", "CM", "W", "W", "ST"]
        st = [dict(pid=f"{tid}{i}", name="", role=r, minutes=90 if i < 9 else 60, goals=0, npxg=base * (i / 10), shots=i // 3)
              for i, r in enumerate(roles)]
        subs = [dict(pid=f"{tid}s{i}", minutes=30, goals=0, npxg=0.05, shots=1) for i in range(2)]
        return dict(tid=tid, name=tid, score=score, starters=st, subs=subs, og_for=0, pen_goals=0,
                    npxg=sum(p["npxg"] for p in st + subs))
    return dict(id=mid, date=date, home=side("H", hg, 0.3), away=side("A", ag, 0.2), pens=[("H10", "H", True)],
                goalmin=[30] * hg + [70] * ag, lines=lines)


class Lines(unittest.TestCase):
    def test_solver_recovers_the_goals_it_was_given(self):
        for lh, la in ((1.9, 0.8), (1.2, 1.2), (0.7, 2.4)):
            h, a = L.match_probs(lh, la)
            sh, sa = L.solve_goals(h, 1 - h - a, a, L.p_over25(lh + la))
            self.assertAlmostEqual(sh, lh, places=3); self.assertAlmostEqual(sa, la, places=3)

    def test_margin_is_removed_proportionally(self):
        self.assertAlmostEqual(sum(L.devig([2.0, 3.4, 3.6])), 1.0)
        self.assertAlmostEqual(L.devig([1.9, 1.9])[0], 0.5)


class Engine(unittest.TestCase):
    CFGS = [dict(team="market", rate="role", minutes="flat"),
            dict(team="market", rate="player", k=8, half=240, a=0.7, minutes="player", km=6, timing=True, pens=True, t1=0.75)]

    def season(self):
        return [match(f"m{i}", f"2025-09-{i + 1:02d}") for i in range(12)]

    def test_starters_plus_substitutes_never_exceed_team_goals_without_own_goals(self):
        for cfg in self.CFGS:
            rows = L.run(self.season(), cfg)
            for fx in {r["fixture"] for r in rows}:
                for tid, G in (("H", 1.6), ("A", 1.1)):
                    total = sum(r["lam"] for r in rows if r["fixture"] == fx and r["team"] == tid)
                    self.assertLess(total, G * 0.99)
                    self.assertGreater(total, G * 0.6)

    def test_a_price_uses_only_earlier_matches(self):
        cfg = self.CFGS[1]
        a = self.season(); b = self.season()
        for p in b[-1]["home"]["starters"]:
            p["npxg"] = 3.0; p["goals"] = 2          # change the LAST match's outcome data
        b[-1]["pens"] = []
        ra = [r for r in L.run(a, cfg) if r["fixture"] == "m11"]; rb = [r for r in L.run(b, cfg) if r["fixture"] == "m11"]
        self.assertEqual([round(r["lam"], 12) for r in ra], [round(r["lam"], 12) for r in rb])

    def test_same_day_matches_do_not_inform_each_other(self):
        cfg = self.CFGS[1]
        a = self.season(); a.append(match("x", "2025-09-12")); a.sort(key=lambda m: (m["date"], m["id"]))
        b = [dict(m) for m in a]
        only = [m for m in a if m["id"] != "m11"]
        ra = [r["lam"] for r in L.run(a, cfg) if r["fixture"] == "x"]; rb = [r["lam"] for r in L.run(only, cfg) if r["fixture"] == "x"]
        self.assertEqual(ra, rb)

    def test_taker_gets_more_than_his_open_play_share(self):
        base = dict(team="market", rate="player", k=8, half=240, a=1, minutes="player", km=6)
        no = {(r["fixture"], r["pid"]): r["lam"] for r in L.run(self.season(), base)}
        yes = {(r["fixture"], r["pid"]): r["lam"] for r in L.run(self.season(), dict(base, pens=True, t1=0.75))}
        self.assertGreater(yes[("m11", "H10")], no[("m11", "H10")])
        self.assertLess(yes[("m11", "H8")], no[("m11", "H8")])

    def test_absent_scorer_moves_the_others_up(self):
        cfg = dict(team="market", rate="player", k=8, half=None, a=1, minutes="flat")
        s = self.season()
        full = {r["pid"]: r["lam"] for r in L.run(s, cfg) if r["fixture"] == "m11"}
        s2 = self.season(); s2[-1]["home"]["starters"][10] = dict(pid="new", name="", role="ST", minutes=90, goals=0, npxg=0, shots=0)
        swap = {r["pid"]: r["lam"] for r in L.run(s2, cfg) if r["fixture"] == "m11"}
        self.assertGreater(swap["H9"], full["H9"])


class Scoring(unittest.TestCase):
    def test_logistic_refit_is_identity_on_calibrated_prices(self):
        import random
        rng = random.Random(1); ps = [rng.uniform(0.02, 0.5) for _ in range(20000)]; ys = [int(rng.random() < p) for p in ps]
        a, b = L.fit_logistic(ps, ys)
        self.assertAlmostEqual(a, 0, delta=0.12); self.assertAlmostEqual(b, 1, delta=0.06)

    def test_roles(self):
        self.assertEqual([L.role_of(x) for x in (11, 34, 38, 59, 64, 75, 83, 85, 115)],
                         ["GK", "CB", "FB", "WM", "DM", "CM", "W", "AM", "ST"])

def league_season(tag, n=12, st_goals=0):
    out = []
    for i in range(n):
        m = match(f"{tag}{i}", f"2025-09-{i + 1:02d}")
        m["league"] = tag
        for side in ("home", "away"):
            m[side]["tid"] = tag + m[side]["tid"]
            for p in m[side]["starters"] + m[side]["subs"]:
                p["pid"] = tag + p["pid"]
            for p in m[side]["starters"]:
                p["npg"] = st_goals if p["role"] == "ST" else 0
        out.append(m)
    return out


class RoundTwo(unittest.TestCase):
    CFG = dict(team="market", rate="player", k=20, half=240, a=0.5, minutes="player", km=3)

    def test_leagues_walked_together_price_exactly_as_walked_apart(self):
        a, b = league_season("a"), league_season("b")
        together = {(r["fixture"], r["pid"]): r["lam"] for r in L.run(a + b, self.CFG)}
        apart = {(r["fixture"], r["pid"]): r["lam"] for r in L.run(a, self.CFG) + L.run(b, self.CFG)}
        self.assertEqual(together, apart)

    def test_carried_history_follows_a_player_to_another_league(self):
        a, b = league_season("a"), league_season("b")
        for m in a:                                             # a prolific striker in league a
            m["home"]["starters"][10].update(pid="star", npxg=1.2, shots=5)
        b[-1]["home"]["starters"][10] = dict(pid="star", name="", role="ST", minutes=90, goals=0, npxg=0, shots=0, npg=0)
        split = {r["pid"]: r["lam"] for r in L.run(a + b, self.CFG) if r["fixture"] == "b11"}
        carried = {r["pid"]: r["lam"] for r in L.run(a + b, dict(self.CFG, pool=True)) if r["fixture"] == "b11"}
        self.assertGreater(carried["star"], split["star"] * 1.2)   # shrunk hard (k 20), so not the full gap
        self.assertLess(carried["bH9"], split["bH9"])           # his team-mates give way

    def test_role_that_scores_above_its_xg_is_priced_up_and_team_total_holds(self):
        s = league_season("a", st_goals=1)
        plain = {r["pid"]: r for r in L.run(s, self.CFG) if r["fixture"] == "a11"}
        fin = {r["pid"]: r for r in L.run(s, dict(self.CFG, fin=15)) if r["fixture"] == "a11"}
        self.assertGreater(fin["aH10"]["lam"], plain["aH10"]["lam"])     # striker
        self.assertLess(fin["aH1"]["lam"], plain["aH1"]["lam"])          # centre back
        self.assertLess(sum(r["lam"] for r in fin.values() if r["team"] == "aH"), 1.6 * 0.99)


class PooledFinishing(unittest.TestCase):
    def test_role_finishing_learned_in_one_league_applies_in_another(self):
        a, b = league_season("a", st_goals=1), league_season("b", n=12)
        cfg = dict(RoundTwo.CFG)
        plain = {r["pid"]: r["lam"] for r in L.run(a + b, cfg) if r["fixture"] == "b11"}
        own = {r["pid"]: r["lam"] for r in L.run(a + b, dict(cfg, fin=15)) if r["fixture"] == "b11"}
        pooled = {r["pid"]: r["lam"] for r in L.run(a + b, dict(cfg, fin_pool=15)) if r["fixture"] == "b11"}
        self.assertAlmostEqual(own["bH10"], plain["bH10"], places=9)   # league b saw no striker goals of its own
        self.assertGreater(pooled["bH10"], plain["bH10"])              # but league a's strikers scored
        self.assertLess(pooled["bH1"], plain["bH1"])

    def test_factor_can_be_limited_to_named_roles(self):
        a = league_season("a", st_goals=1)
        cfg = dict(RoundTwo.CFG)
        plain = {r["pid"]: r for r in L.run(a, cfg) if r["fixture"] == "a11"}
        only_cb = {r["pid"]: r for r in L.run(a, dict(cfg, fin_pool=15, fin_roles=["CB"])) if r["fixture"] == "a11"}
        self.assertLess(only_cb["aH1"]["share"], plain["aH1"]["share"])            # centre back down
        self.assertGreater(only_cb["aH10"]["share"], plain["aH10"]["share"])       # others take up the slack
        every = {r["pid"]: r for r in L.run(a, dict(cfg, fin_pool=15)) if r["fixture"] == "a11"}
        self.assertGreater(every["aH10"]["share"], only_cb["aH10"]["share"])       # striker's own factor is not applied


class Upcoming(unittest.TestCase):
    CFG = dict(team="market", rate="player", k=8, half=240, a=0.7, minutes="player", km=6, pens=True, t1=0.9, pool=True)

    def played(self):
        return [match(f"m{i}", f"2025-09-{i + 1:02d}") for i in range(12)]

    def upcoming(self, mid, date):
        m = match(mid, date)
        m["future"] = True
        return m

    def test_a_fixture_not_yet_played_is_priced(self):
        rows = [r for r in L.run(self.played() + [self.upcoming("next", "2025-09-20")], self.CFG) if r["fixture"] == "next"]
        self.assertEqual(len(rows), 20)
        self.assertTrue(all(0 < r["p"] < 1 for r in rows))

    def test_a_fixture_not_yet_played_never_enters_history(self):
        both = L.run(self.played() + [self.upcoming("first", "2025-09-20"), self.upcoming("second", "2025-09-23")], self.CFG)
        alone = L.run(self.played() + [self.upcoming("second", "2025-09-23")], self.CFG)
        pick = lambda rows: [(r["pid"], round(r["lam"], 12)) for r in rows if r["fixture"] == "second"]
        self.assertEqual(pick(both), pick(alone))

    def test_each_price_says_how_much_of_it_is_penalties(self):
        rows = [r for r in L.run(self.played() + [self.upcoming("next", "2025-09-20")], self.CFG) if r["fixture"] == "next" and r["team"] == "H"]
        taker = next(r for r in rows if r["pid"] == "H10")
        other = next(r for r in rows if r["pid"] == "H9")
        self.assertGreater(taker["lam_pen"], 5 * other["lam_pen"])
        self.assertTrue(all(0 <= r["lam_pen"] < r["lam"] for r in rows))

    def test_a_named_first_taker_outranks_penalty_history(self):
        nxt = self.upcoming("next", "2025-09-20")
        nxt["home"]["starters"][8]["pen_order"] = 0            # the club's named taker; H10 has the history
        rows = {r["pid"]: r for r in L.run(self.played() + [nxt], self.CFG) if r["fixture"] == "next" and r["team"] == "H"}
        self.assertGreater(rows["H8"]["lam_pen"], 5 * rows["H10"]["lam_pen"])
        away = {r["pid"]: r for r in L.run(self.played() + [nxt], self.CFG) if r["fixture"] == "next" and r["team"] == "A"}
        plain = {r["pid"]: r for r in L.run(self.played() + [self.upcoming("next", "2025-09-20")], self.CFG) if r["fixture"] == "next" and r["team"] == "A"}
        self.assertEqual({k: v["lam"] for k, v in away.items()}, {k: v["lam"] for k, v in plain.items()})


if __name__ == "__main__":
    unittest.main()
