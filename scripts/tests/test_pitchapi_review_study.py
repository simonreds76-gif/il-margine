import copy
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pitchapi_review_study import study, sample


class ProposedRule(unittest.TestCase):
    def setUp(self):
        self.clubs={k:{"name":k,"status":"confirmed","ids":{"feed":i,"pitchapi":"t"+k},"links":{"pitchapi":{"status":"confirmed"}}} for i,k in enumerate(("North","South"),1)}
        self.people={"A":{"name":"Álex Jones","status":"confirmed","ids":{"feed":11},"clubs":[{"club":"North","from":"2026-06-01","to":"2026-06-30","status":"confirmed"}]}}
        self.matches={"p1":{("tNorth","tNorth","tSouth","2026-06-01","2026-06-01","Alex Jones","",True)}}
        self.sheets={"f":["2026-06-01",{"home":[1,[[11,"Álex Jones","FW"]]],"away":[2,[[12,"Other Player","MF"]]]}]}
        self.reviews={"pitchapi-player/p1":{"kind":"pitchapi-player","status":"review","candidates":["A"]}}
    def run_study(self):
        return study(self.people,self.clubs,self.reviews,self.sheets,self.matches,{},set(),{("2026-06-01","tNorth","tSouth")})
    def test_exact_unique_and_no_writes(self):
        before=copy.deepcopy((self.people,self.reviews))
        self.assertEqual(self.run_study()[0]["reason"],"eligible")
        self.assertEqual((self.people,self.reviews),before)
    def test_unconfirmed_club_duplicate_owner_and_open_reverse_claim(self):
        self.clubs["North"]["links"]["pitchapi"]["status"]="probable"
        self.assertNotEqual(self.run_study()[0]["reason"],"eligible")
        self.clubs["North"]["links"]["pitchapi"]["status"]="confirmed"
        self.people["A"]["ids"]["pitchapi"]="different"
        self.assertNotEqual(self.run_study()[0]["reason"],"eligible")
        self.people["A"]["ids"].pop("pitchapi")
        self.reviews["pitchapi-player/p2"]=dict(self.reviews["pitchapi-player/p1"])
        self.assertNotIn("eligible",{r["reason"] for r in self.run_study()})
    def test_two_sides_or_wrong_date_or_held_sheet_cannot_confirm(self):
        self.sheets["f"][1]["away"][1].append([22,"Alex Jones","FW"])
        self.assertNotEqual(self.run_study()[0]["reason"],"eligible")
        self.sheets["f"][1]["away"][1].pop()
        self.reviews["bad-sheet/f"]={"kind":"bad-sheet","active_failure":True}
        self.assertNotEqual(self.run_study()[0]["reason"],"eligible")
        self.reviews.pop("bad-sheet/f")
        self.people["A"]["clubs"][0]["from"]="2026-06-02"
        self.assertNotEqual(self.run_study()[0]["reason"],"eligible")
    def test_incomplete_pitch_fixture_and_flagged_canonical_player(self):
        self.assertNotEqual(study(self.people,self.clubs,self.reviews,self.sheets,self.matches,{},set(),set())[0]["reason"],"eligible")
        self.reviews["spot-check/mock"]={"kind":"spot-check","status":"review","link":{"entity":"player","source":"pitchapi","id":"A","key":"mock"}}
        self.assertNotEqual(self.run_study()[0]["reason"],"eligible")
    def test_dob_dispute_and_partial_names(self):
        self.people["A"]["date_of_birth"]="1999-01-01"
        obs=next(iter(self.matches["p1"]))
        self.matches["p1"]={(*obs[:6],"2000-01-01",True)}
        self.assertNotEqual(self.run_study()[0]["reason"],"eligible")
        self.matches["p1"]={(*obs[:5],"A Jones","",True)}
        self.assertNotEqual(self.run_study()[0]["reason"],"eligible")
        self.matches["p1"]={obs}
        self.assertNotEqual(study(self.people,self.clubs,self.reviews,self.sheets,self.matches,{},{"p1"},{("2026-06-01","tNorth","tSouth")})[0]["reason"],"eligible")
    def test_stratified_twenty_repeat_on_reversed_input(self):
        rows=[{"pitch_id":str(i),"reason":"a" if i<99 else "b"} for i in range(100)]
        a=sample(rows)
        self.assertEqual(a,sample(list(reversed(rows))))
        self.assertEqual(len({r["pitch_id"] for r in a}),20)
        self.assertEqual({r["reason"] for r in a},{"a","b"})
