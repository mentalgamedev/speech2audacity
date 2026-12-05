from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
import wave
import shutil

from alignment import Review
from speech2audacity import Line,Region,read_script
from production import script_html
from project import Snapshot,fingerprint
from game_project import new_game,save_game,load_game,put_session,open_session,overview
from delivery import deliver,select_preferred,approved_candidates
from game_recovery import write_recovery,read_recovery,clear_recovery,recovery_file


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.path=self.root/"Game.s4g"
        self.speech=self.root/"Assets"/"Resources"/"Speech"
        self.speech.mkdir(parents=True)
        self.lines=[Line("1","A","Hello","A1","Resources/Speech/Actor/A1"),
                    Line("2","B","Goodbye","B2","Resources/Speech/B2")]
        self.script=self.root/"script.html"
        self.script.write_text(script_html(self.lines),encoding="utf-8")
        self.audio=self.root/"source.wav"
        with wave.open(str(self.audio),"wb") as w:
            w.setparams((1,2,1000,0,"NONE","not compressed"))
            w.writeframes(b"\x01\x00"*1000+b"\x02\x00"*1000)
        self.snap=Snapshot.initial([Review(Region(i,i+1,l.name),()) for i,l in enumerate(self.lines)])
        self.snap=self.snap.mark(0,"Approved").mark(1,"Approved")
        self.data=dict(script=self.script,audio=self.audio,lines=read_script(self.script),
            inputs={"script":str(self.script),"audio":str(self.audio),"character":""},
            hashes={"script":fingerprint(self.script),"audio":fingerprint(self.audio)},
            duration=2,summary="Synthetic",original=self.snap)
        doc=new_game("Game",self.path,{"master":str(self.script),"speech":str(self.speech),"unity":str(self.root)})
        self.doc,key=put_session(doc,self.path,self.data,self.snap,"")
        self.data["game_session_id"]=key
        save_game(self.path,self.doc,create=True)

    def test_delivery_verify_and_identical(self):
        doc,written,identical=deliver(self.doc,self.path,self.data,self.snap,self.speech,self.lines)
        self.assertEqual(len(written),2)
        self.assertEqual(identical,())
        nested=self.speech/"Actor"/"A1.wav"
        with wave.open(str(nested),"rb") as w:
            self.assertEqual(w.readframes(1000),b"\x01\x00"*1000)
        save_game(self.path,doc)
        doc=load_game(self.path)
        self.assertEqual([e.verification for e in overview(doc,self.path,True).inventory.entries],["Verified export"]*2)
        _,written,identical=deliver(doc,self.path,self.data,self.snap,self.speech,self.lines)
        self.assertEqual(written,())
        self.assertEqual(len(identical),2)
        with wave.open(str(nested),"wb") as w:
            w.setparams((1,2,1000,0,"NONE","not compressed"))
            w.writeframes(b"\x03\x00"*1000)
        self.assertEqual(overview(doc,self.path,True).inventory.entries[0].verification,"Checksum differs")

    def test_different_existing_file_preflight(self):
        target=self.speech/"B2.wav"
        target.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):deliver(self.doc,self.path,self.data,self.snap,self.speech,self.lines)
        self.assertEqual(target.read_bytes(),b"existing")
        self.assertFalse((self.speech/"Actor"/"A1.wav").exists())
        target.unlink()
        (self.speech/"B2.ogg").write_bytes(b"other")
        with self.assertRaises(ValueError):deliver(self.doc,self.path,self.data,self.snap,self.speech,self.lines)

    def test_cross_session_approval(self):
        doc,key=put_session(self.doc,self.path,self.data,self.snap,"")
        self.assertEqual(len(approved_candidates(doc,self.lines[0])),2)
        with self.assertRaises(ValueError):deliver(doc,self.path,self.data,self.snap,self.speech,self.lines)
        for i,line in enumerate(self.lines):
            doc=select_preferred(doc,line,self.data["game_session_id"],i)
        self.assertEqual(len(approved_candidates(doc,self.lines[0])),1)
        self.assertEqual(doc["sessions"][1]["session"]["current"]["states"],["Needs review","Needs review"])
        updated,_,_=deliver(doc,self.path,self.data,self.snap,self.speech,self.lines)
        changed,_=put_session(updated,self.path,self.data,self.snap.mark(0,"Needs review"),"",self.data["game_session_id"])
        self.assertEqual(overview(changed,self.path,True).inventory.entries[0].verification,"Matches prior export; approval unresolved")

    def test_reject_outdated_or_outside_root(self):
        with self.assertRaises(ValueError):
            deliver(self.doc,self.path,self.data,self.snap,self.speech,[replace(self.lines[0],text="Changed"),self.lines[1]])
        with self.assertRaises(ValueError):
            deliver(self.doc,self.path,self.data,self.snap,self.speech,[replace(self.lines[0],resource_path="Resources/Other/A1"),self.lines[1]])

    def test_relink_and_recovery(self):
        new_audio=self.root/"moved.wav"
        shutil.move(self.audio,new_audio)
        data=open_session(self.path,self.doc,self.data["game_session_id"],overrides={"audio":str(new_audio)})
        self.assertTrue(data["audio"].samefile(new_audio))
        changed=self.snap.mark(0,"Needs review")
        write_recovery(self.path,self.doc,data,changed,"")
        restored,key=read_recovery(self.path)
        self.assertEqual(open_session(self.path,restored,key)["history"].current,changed)
        self.assertEqual(load_game(self.path),self.doc)
        modified={**self.doc,"name":"Changed project"}
        save_game(self.path,modified)
        with self.assertRaises(ValueError):read_recovery(self.path)
        self.assertTrue(recovery_file(self.path).exists())
        clear_recovery(self.path)
        self.assertFalse(recovery_file(self.path).exists())

    def test_recovery_new_session(self):
        data={k:v for k,v in self.data.items() if k!="game_session_id"}
        write_recovery(self.path,self.doc,data,self.snap,"")
        restored,key=read_recovery(self.path)
        self.assertEqual(len(restored["sessions"]),2)
        self.assertNotEqual(key,self.data["game_session_id"])


if __name__=="__main__":
    unittest.main()
