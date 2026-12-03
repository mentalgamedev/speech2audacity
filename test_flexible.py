import tempfile
import unittest
from pathlib import Path
import json

from project import (Snapshot, History, UNASSIGNED, encode, decode, free_takes,
                     fingerprint, save_project, load_project, store_transcripts, valid_evidence)
from speech2audacity import Line, Region, read_script
from alignment import Review
from production import script_html
from recognition import compare


class FlexibleTests(unittest.TestCase):
    def setUp(self):
        self.lines=[Line("1","A","A longer sentence","A1"),Line("2","A","Right","A2")]
        self.snap=Snapshot.initial([Review(Region(0,1,"A1"),()),Review(Region(2,3,"A2"),())])

    def test_alternatives_and_preferred_export(self):
        snap,i=self.snap.insert(1,2,4)
        snap=snap.assign(i,0,2)
        plan=snap.plan_export(self.lines,False)
        self.assertEqual([r.name for r in plan.regions],["A2"])
        self.assertEqual((plan.ambiguous,plan.alternatives,plan.missing),(1,1,0))
        snap=snap.mark(0,"Approved").mark(1,"Approved")
        self.assertEqual(snap.states,("Needs review","Approved","Unreviewed"))
        self.assertEqual([(r.name,r.start) for r in snap.export_regions(self.lines,False)],[("A1",1),("A2",2)])
        self.assertEqual([r.name for r in snap.export_regions(self.lines,True)],["A1"])

    def test_split_merge_remove_and_undo(self):
        initial=self.snap.mark(0,"Approved")
        split=initial.split(0,.4)
        self.assertEqual(split.assignments,(0,UNASSIGNED,1))
        self.assertEqual(split.states,("Unreviewed",)*3)
        self.assertEqual(split.merge_next(0).slots[0].region,initial.slots[0].region)
        h=History(initial)
        h.change(split)
        self.assertEqual(h.undo(),initial)
        self.assertEqual(h.redo(),split)
        self.assertEqual(split.remove(2).plan_export(self.lines).missing,1)
        self.assertEqual(self.snap.merge_next(0).assignments,(UNASSIGNED,))

    def test_unassigned_cannot_approve_or_export(self):
        s=self.snap.assign(0,UNASSIGNED,2)
        with self.assertRaises(ValueError):s.mark(0,"Approved")
        self.assertEqual([r.name for r in s.export_regions(self.lines,False)],["A2"])
        self.assertEqual(s.plan_export(self.lines).missing,1)
        self.assertEqual(compare(s,self.lines,{0:"Right"})[0].status,"Unassigned audio")

    def test_invalid_bounds_and_duplicate_approval(self):
        with self.assertRaises(ValueError):self.snap.insert(.5,1.5,4)
        with self.assertRaises(ValueError):self.snap.split(0,1)
        snap=self.snap.assign(1,0,2)
        obj=encode(snap)
        obj["states"]=["Approved","Approved"]
        with self.assertRaises(ValueError):decode(obj,self.lines,4,version=2)

    def test_free_takes(self):
        levels=[-90]*10+[-10]*20+[-90]*25+[-10]*10+[-90]*10
        snap=free_takes(levels,.02,len(levels)*.02)
        self.assertEqual(snap.assignments,(UNASSIGNED,UNASSIGNED))
        self.assertEqual(len(snap.slots),2)
        self.assertLessEqual(snap.slots[0].region.end,snap.slots[1].region.start)

    def test_evidence_tracks_bounds_across_insert(self):
        evidence=store_transcripts({},self.snap,{1:"Right"})
        inserted,i=self.snap.insert(1,2,4)
        self.assertEqual(valid_evidence(evidence,inserted)["2"]["text"],"Right")
        self.assertEqual(valid_evidence(evidence,inserted.split(2,2.5)),{})

    def test_legacy_and_v2_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            script=root/"script.html"
            script.write_text(script_html(self.lines),encoding="utf-8")
            data=dict(script=script,audio=None,lines=read_script(script),
                      inputs={"script":str(script),"audio":"","character":""},
                      hashes={"script":fingerprint(script),"audio":None},
                      duration=4,summary="Synthetic",original=self.snap)
            path=root/"session.s2a"
            save_project(path,data,self.snap)
            obj=json.loads(path.read_text())
            obj["version"]=1
            path.write_text(json.dumps(obj))
            self.assertEqual(load_project(path)["history"].current,self.snap)
            flexible,i=self.snap.insert(1,2,4)
            flexible=flexible.assign(i,0,2).mark(i,"Approved")
            save_project(path,data,flexible)
            self.assertEqual(json.loads(path.read_text())["version"],2)
            self.assertEqual(load_project(path)["history"].current,flexible)
            empty=self.snap.remove(1).remove(0)
            save_project(path,data,empty)
            self.assertEqual(load_project(path)["history"].current,empty)


if __name__=="__main__":
    unittest.main()
