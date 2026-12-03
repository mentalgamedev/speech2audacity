import tempfile
import unittest
from pathlib import Path
import shutil
from alignment import Review
from speech2audacity import Line, Region, read_script
from project import (Snapshot, fingerprint, save_project, load_project,
                     valid_evidence, store_transcripts)
from production import script_html


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.folder=self.root/"original"
        self.folder.mkdir()
        script=self.folder/"script.html"
        script.write_text(script_html([Line("1","A","Hello","A1")]),encoding="utf-8")
        self.snap=Snapshot.initial([Review(Region(0,1,"A1"),())])
        self.data=dict(script=script,audio=None,lines=read_script(script),
                       inputs={"script":str(script),"audio":"","character":""},
                       hashes={"script":fingerprint(script),"audio":None},
                       duration=1,summary="Synthetic",original=self.snap)

    def test_backup_previous_version(self):
        path=self.folder/"project.s2a"
        save_project(path,self.data,self.snap)
        changed=self.snap.mark(0,"Approved")
        save_project(path,self.data,changed,backup=True)
        self.assertEqual(load_project(path)["history"].current,changed)
        self.assertEqual(load_project(path.with_suffix(".s2a.bak"))["history"].current,self.snap)

    def test_move_directory(self):
        path=self.folder/"project.s2a"
        save_project(path,self.data,self.snap)
        dest=self.root/"relocated"
        shutil.move(str(self.folder),dest)
        loaded=load_project(dest/"project.s2a")
        self.assertTrue(loaded["script"].samefile(dest/"script.html"))
        self.assertEqual(loaded["history"].current,self.snap)

    def test_manual_relocation_checks_hash(self):
        path=self.folder/"project.s2a"
        save_project(path,self.data,self.snap)
        new=self.root/"renamed.html"
        self.data["script"].rename(new)
        self.assertTrue(load_project(path,{"script":new})["script"].samefile(new))
        new.write_text("changed")
        with self.assertRaisesRegex(ValueError,"changed"):
            load_project(path,{"script":new})

    def test_evidence_roundtrip_and_boundary_invalidation(self):
        self.data["recognition"]=store_transcripts({},self.snap,{0:"Hello"})
        path=self.folder/"project.s2a"
        save_project(path,self.data,self.snap)
        self.assertEqual(load_project(path)["recognition"]["0"]["text"],"Hello")
        edited=self.snap.with_review(0,Review(Region(0,.5,"A1"),()))
        self.assertEqual(valid_evidence(self.data["recognition"],edited),{})
        save_project(path,self.data,edited)
        self.assertEqual(load_project(path)["recognition"],{})

    def test_evidence_survives_review_change(self):
        e=store_transcripts({},self.snap,{0:"Hello"})
        self.assertEqual(valid_evidence(e,self.snap.mark(0,"Approved")),e)


if __name__=="__main__":
    unittest.main()
