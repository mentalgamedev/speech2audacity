import json
from pathlib import Path
import tempfile
import unittest
import wave
import shutil

from alignment import Review
from speech2audacity import Line,Region,read_script
from project import Snapshot,fingerprint
from production import script_html
from game_project import (new_game,save_game,load_game,put_session,open_session,overview,
                          settings_values,rename_session,remove_session)


class GameTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/"Game"
        self.root.mkdir()
        self.path=self.root/"Game.s4g"
        self.master=self.root/"master.html"
        self.lines=[Line("1","A","Hello","A1"),Line("2","B","Goodbye","B2")]
        self.master.write_text(script_html(self.lines),encoding="utf-8")
        self.speech=self.root/"Speech"
        self.speech.mkdir()
        self.doc=new_game("Game",self.path,{"master":str(self.master),"speech":str(self.speech)})
        save_game(self.path,self.doc,create=True)

    def wav(self,path):
        with wave.open(str(path),"wb") as w:
            w.setparams((1,2,1000,0,"NONE","not compressed"))
            w.writeframes(b"\x01\x00"*1000)

    def session(self,index,approved=True,line=None):
        line=line or self.lines[index]
        script=self.root/f"batch{index}.html"
        script.write_text(script_html([line]),encoding="utf-8")
        audio=self.root/f"batch{index}.wav"
        self.wav(audio)
        original=Snapshot.initial([Review(Region(0,1,line.name),())])
        snap=original.mark(0,"Approved") if approved else original
        return dict(script=script,audio=audio,lines=read_script(script),
                    inputs={"script":str(script),"audio":str(audio),"character":""},
                    hashes={"script":fingerprint(script),"audio":fingerprint(audio)},
                    duration=1,summary="Synthetic",original=original),snap

    def test_multiple_sessions_save_load_and_edit(self):
        data,snap=self.session(0)
        doc,key=put_session(self.doc,self.path,data,snap,"")
        data2,snap2=self.session(1)
        doc,key2=put_session(doc,self.path,data2,snap2,"")
        save_game(self.path,doc)
        loaded=load_game(self.path)
        self.assertEqual(len(loaded["sessions"]),2)
        restored=open_session(self.path,loaded,key)
        self.assertEqual(restored["history"].current,snap)
        self.assertEqual(restored["game_session_id"],key)
        changed=snap.mark(0,"Needs review")
        doc,same=put_session(loaded,self.path,restored,changed,"",key)
        self.assertEqual(same,key)
        self.assertEqual(len(doc["sessions"]),2)
        save_game(self.path,doc)
        self.assertEqual(open_session(self.path,load_game(self.path),key)["history"].current,changed)
        self.assertEqual(open_session(self.path,load_game(self.path),key2)["history"].current,snap2)
        self.assertEqual(load_game(self.path.with_suffix(".s4g.bak")),loaded)

    def test_recursive_inventory_and_coverage(self):
        data,snap=self.session(0)
        doc,_=put_session(self.doc,self.path,data,snap,"")
        nested=self.speech/"nested"
        nested.mkdir()
        self.wav(nested/"A1.wav")
        result=overview(doc,self.path,True)
        self.assertEqual([(r.recorded,r.approved) for r in result.rows],[(1,1),(0,0)])
        self.assertEqual([e.status for e in result.inventory.entries],["Check","Missing"])
        self.wav(self.speech/"A1.wav")
        self.assertEqual(overview(doc,self.path,True).inventory.entries[0].status,"Duplicate")

    def test_mismatch_and_unavailable_source(self):
        data,snap=self.session(0,line=Line("1","A","Different","A1"))
        doc,_=put_session(self.doc,self.path,data,snap,"")
        r=overview(doc,self.path)
        self.assertEqual((r.rows[0].recorded,r.rows[0].approved,r.rows[0].outdated),(0,0,1))
        data["audio"].unlink()
        self.assertEqual(len(overview(doc,self.path).unavailable),1)

    def test_move_directory(self):
        data,snap=self.session(0)
        doc,key=put_session(self.doc,self.path,data,snap,"")
        save_game(self.path,doc)
        dest=self.root.parent/"Moved"
        shutil.move(self.root,dest)
        path=dest/"Game.s4g"
        doc=load_game(path)
        self.assertTrue(Path(settings_values(doc,path)["master"]).samefile(dest/"master.html"))
        self.assertEqual(open_session(path,doc,key)["history"].current,snap)

    def test_rename_remove_and_protection(self):
        data,snap=self.session(0)
        doc,key=put_session(self.doc,self.path,data,snap,"")
        renamed=rename_session(doc,key,"New name")
        self.assertEqual(renamed["sessions"][0]["name"],"New name")
        self.assertEqual(remove_session(renamed,key)["sessions"],[])
        with self.assertRaises((ValueError,FileExistsError)):
            save_game(self.master,doc)
        self.assertTrue(data["audio"].is_file())

    def test_no_master_uses_saved_sheets(self):
        doc=new_game("Game",self.path)
        data,snap=self.session(0)
        doc,_=put_session(doc,self.path,data,snap,"")
        r=overview(doc,self.path)
        self.assertEqual(len(r.rows),1)
        self.assertIn("only",r.basis)


if __name__=="__main__":
    unittest.main()
