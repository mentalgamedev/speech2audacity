import struct
import tempfile
import unittest
import wave
from pathlib import Path

from alignment import Review
from audio_tools import ExportOptions, export_processed
from speech2audacity import Line, Region, read_script, write_labels
from project import Snapshot, History, decode, encode, fingerprint, save_project, load_project


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.lines=[Line("1","A","A long sentence with many words","A1"),
                    Line("2","A","Right","A2")]
        self.initial=Snapshot.initial([Review(Region(0,.69,"A1"),("Unusual duration",)),
                                       Review(Region(1,3.27,"A2"),("Unusual duration",))])

    def test_suggest_and_swap(self):
        self.assertEqual(self.initial.suggestions(self.lines),{0:1,1:0})
        fixed=self.initial.swap(0,1)
        self.assertEqual(fixed.assignments,(1,0))
        self.assertEqual([(r.start,r.end,r.name) for r in fixed.export_regions(self.lines)],
                         [(0,.69,"A2"),(1,3.27,"A1")])
        self.assertEqual(fixed.suggestions(self.lines),{})

    def test_approval_and_missing(self):
        fixed=self.initial.swap(0,1).mark(1,"Approved").mark(0,"Missing")
        self.assertEqual([r.name for r in fixed.export_regions(self.lines)],["A1"])
        self.assertEqual(fixed.export_regions(self.lines,True),fixed.export_regions(self.lines))
        self.assertEqual(fixed.swap(0,1).states,("Unreviewed","Unreviewed"))

    def test_export_plan_counts_and_explicit_override(self):
        lines = [*self.lines, Line("3", "A", "Still pending", "A3"),
                 Line("4", "A", "Missing", "A4")]
        snapshot = Snapshot.initial(Review(Region(i, i + 1, line.name), ())
                                    for i, line in enumerate(lines))
        snapshot = (snapshot.mark(0, "Approved").mark(1, "Needs review")
                    .mark(3, "Missing"))
        safe = snapshot.plan_export(lines)
        override = snapshot.plan_export(lines, approved_only=False)
        self.assertEqual((safe.approved, safe.unreviewed, safe.needs_review, safe.missing),
                         (1, 1, 1, 1))
        self.assertEqual([r.name for r in safe.regions], ["A1"])
        self.assertEqual([r.name for r in override.regions], ["A1", "A2", "A3"])
        self.assertIn("1 of 4 lines to export", safe.summary)
        self.assertIn("2 awaiting approval (excluded)", safe.summary)
        self.assertIn("2 awaiting approval (included)", override.summary)

    def test_export_plan_unequal_counts(self):
        lines = [*self.lines, Line("3", "A", "Another line", "A3")]
        snapshot = Snapshot.initial(Review(Region(i, i+1, line.name), ())
                                    for i,line in enumerate(lines)).mark(0, "Approved")
        safe = snapshot.plan_export(lines)
        self.assertEqual((safe.approved, safe.unreviewed, safe.needs_review, safe.missing),
                         (1, 2, 0, 0))
        self.assertIn("1 approved. 2 awaiting approval", safe.summary)

    def test_swapped_audio_and_labels_export_only_after_reapproval(self):
        previously_approved = self.initial.mark(0, "Approved").mark(1, "Approved")
        swapped = previously_approved.swap(0, 1)
        self.assertEqual(swapped.plan_export(self.lines).regions, ())
        plan = swapped.mark(0, "Approved").plan_export(self.lines)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            audio = root / "source.wav"
            with wave.open(str(audio), "wb") as handle:
                handle.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                handle.writeframes(struct.pack("<h", 123) * 8000 +
                                   struct.pack("<h", 456) * 24000)
            export_processed(audio, root, plan.regions, ExportOptions())
            self.assertFalse((root / "A1.wav").exists())
            with wave.open(str(root / "A2.wav"), "rb") as handle:
                self.assertEqual(handle.getnframes(), 5520)
                self.assertEqual(handle.readframes(1), struct.pack("<h", 123))
            labels = root / "labels.txt"
            write_labels(labels, plan.regions)
            self.assertEqual(labels.read_text(), "0.000000\t0.690000\tA2\n")

    def test_history(self):
        h=History(self.initial)
        fixed=self.initial.swap(0,1)
        h.change(fixed)
        h.change(fixed.mark(0,"Approved"))
        self.assertEqual(h.undo(),fixed)
        self.assertEqual(h.undo(),self.initial)
        self.assertEqual(h.redo(),fixed)
        h.change(fixed.mark(1,"Missing"))
        self.assertEqual(h.redo_stack,[])

    def test_invalid_assignments(self):
        obj=encode(self.initial)
        obj["assignments"]=[0,0]
        with self.assertRaises(ValueError):
            decode(obj,self.lines,4)

    def test_project_roundtrip_and_changed_source(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            script=p/"script.html"
            script.write_text("".join(
                f"<table><tr><td>Line ID:</td><td>{l.id}</td></tr>"
                f"<tr><td>Character:</td><td>{l.character}</td></tr>"
                f"<tr><td>Line text:</td><td>{l.text}</td></tr>"
                f"<tr><td>Audio file:</td><td>Speech/{l.name}</td></tr></table>"
                for l in self.lines),encoding="utf-8")
            data=dict(script=script,audio=None,lines=read_script(script),
                      inputs={"script":str(script),"audio":"","character":""},
                      hashes={"script":fingerprint(script),"audio":None},
                      duration=4,summary="Synthetic",original=self.initial)
            path=p/"test.s2a"
            current=self.initial.swap(0,1).mark(1,"Approved")
            save_project(path,data,current,"output")
            loaded=load_project(path)
            self.assertEqual(loaded["history"].current,current)
            self.assertEqual(loaded["original"],self.initial)
            self.assertEqual(loaded["output"],"output")
            self.assertEqual([r.name for r in loaded["history"].current.plan_export(loaded["lines"]).regions], ["A1"])
            script.write_text("changed")
            with self.assertRaisesRegex(ValueError,"changed"):
                load_project(path)


if __name__=="__main__":
    unittest.main()
