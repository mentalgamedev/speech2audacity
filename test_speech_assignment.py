import unittest
from alignment import Review
from speech2audacity import Line,Region
from project import Snapshot,History,UNASSIGNED
from speech_assignment import ScriptMatcher,apply_suggestions,projected_coverage
from recognition import similarity


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        self.lines=[Line("1","A","The train leaves from platform seven","A1"),
                    Line("2","B","Check the timetable before leaving","B2"),
                    Line("3","A","Right","A3")]
        self.snap=Snapshot.initial([Review(Region(i,i+1,"Unassigned"),()) for i in range(4)],unassigned=True)

    def test_out_of_order_and_repeated_takes(self):
        heard={0:self.lines[1].text,1:self.lines[0].text,2:self.lines[1].text,3:self.lines[2].text}
        matcher=ScriptMatcher(self.lines)
        findings=matcher.findings(self.snap,heard)
        self.assertEqual([f.proposed for f in findings],[1,0,1,2])
        self.assertEqual(projected_coverage(self.snap,self.lines,findings),((),(1,)))
        result=apply_suggestions(self.snap,self.lines,heard,range(4),matcher)
        self.assertEqual(result.assignments,(1,0,1,2))
        self.assertEqual(result.states,("Unreviewed",)*4)
        self.assertEqual([s.region for s in result.slots],[s.region for s in self.snap.slots])
        self.assertEqual(result.plan_export(self.lines,False).ambiguous,1)
        self.assertEqual(result.plan_export(self.lines).regions,())
        h=History(self.snap)
        h.change(result)
        self.assertEqual(h.undo(),self.snap)

    def test_duplicate_and_near_duplicate_ambiguous(self):
        lines=[*self.lines,Line("4","B","Right!","B4")]
        found=ScriptMatcher(lines).findings(self.snap,{0:"Right"})[0]
        self.assertEqual(found.status,"Ambiguous")
        self.assertIsNone(found.proposed)
        lines=[Line("1","A","We will meet at the station tonight","A1"),
               Line("2","A","We will meet at the station tomorrow","A2")]
        found=ScriptMatcher(lines).findings(self.snap,{0:"We will meet at the station tonight"})[0]
        self.assertIsNone(found.proposed)

    def test_protected_and_existing_assignment(self):
        snap=self.snap.assign(0,0,3).mark(0,"Approved").assign(1,1,3).mark(1,"Missing").assign(2,2,3)
        heard={0:self.lines[1].text,1:self.lines[0].text,2:"Right",3:self.lines[0].text}
        f=ScriptMatcher(self.lines).findings(snap,heard)
        self.assertEqual([x.status for x in f],["Protected review state","Protected review state","Current assignment matches","Suggested assignment"])
        with self.assertRaises(ValueError):apply_suggestions(snap,self.lines,heard,[0,3])
        after=apply_suggestions(snap,self.lines,heard,[3])
        self.assertEqual(after.states[0],"Approved")
        self.assertEqual(after.assignments,(0,1,2,0))

    def test_empty_short_fuzzy_and_unrelated(self):
        f=ScriptMatcher(self.lines).findings(self.snap,{0:"",1:"Rite",2:"Unrelated",3:"!!!"})
        self.assertTrue(all(x.proposed is None for x in f))
        self.assertEqual(f[0].status,"No transcript")

    def test_rank_matches_exhaustive_similarity(self):
        lines=[*self.lines,*[Line(str(i),"A",f"Platform number {i} is closed today",f"A{i}") for i in range(4,50)]]
        matcher=ScriptMatcher(lines)
        from recognition import normalize
        for heard in ("Platform number 23 is closed today","Check timetable","Right","The train is late"):
            ranked=matcher.rank(normalize(heard))
            expected=sorted(((i,similarity(l.text,heard)) for i,l in enumerate(lines)),key=lambda x:(-x[1],x[0]))[:3]
            expected=[x for x in expected if x[1]>0]
            self.assertEqual([c.index for c in ranked],[i for i,s in expected])
            for c,(_,score) in zip(ranked,expected):self.assertAlmostEqual(c.score,score)

    def test_invalid_and_stale_suggestion(self):
        matcher=ScriptMatcher(self.lines)
        with self.assertRaises(ValueError):matcher.findings(self.snap,{99:"Right"})
        with self.assertRaises(ValueError):apply_suggestions(self.snap,self.lines,{0:"Right"},[0,0])
        updated=self.snap.assign(0,2,3)
        with self.assertRaises(ValueError):apply_suggestions(updated,self.lines,{0:"Right"},[0])

    def test_fuzzy_long_line(self):
        lines=[Line("1","A","Please collect your luggage from the platform before departure","A1"),
               Line("2","B","The station is closed","B2")]
        heard={0:"Please collect your luggage from the platform before departing"}
        f=ScriptMatcher(lines).findings(self.snap,heard)[0]
        self.assertEqual(f.proposed,0)


if __name__=="__main__":
    unittest.main()
