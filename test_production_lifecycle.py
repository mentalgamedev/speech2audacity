"""Synthetic game production lifecycle; no private scripts or external model needed."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
import wave

from alignment import auto_fit
from audio_tools import analyze_pcm
from delivery import deliver
from game_project import new_game,save_game,load_game,put_session,open_session,overview
from game_recovery import write_recovery,read_recovery
from production import script_html,create_batches
from project import Snapshot,fingerprint,free_takes
from script_revisions import capture_revision,import_revision,worklist,recording_entries,acknowledge
from speech2audacity import Line,read_script
from speech_assignment import apply_suggestions


class ProductionLifecycleTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.path=self.root/"Game.s4g"
        self.speech=self.root/"Assets"/"Resources"/"Speech"
        self.speech.mkdir(parents=True)
        self.master=self.root/"master.html"
        self.lines=[Line("1","A","The train is arriving","A1","Resources/Speech/A/A1"),
                    Line("2","B","Please check your ticket","B2","Resources/Speech/B/B2")]
        self.master.write_text(script_html(self.lines),encoding="utf-8")
        self.doc=capture_revision(new_game("Synthetic game",self.path,{"master":str(self.master),"unity":str(self.root),"speech":str(self.speech)}),self.lines)
        save_game(self.path,self.doc,create=True)

    def recording(self,sheet,segments,free=False):
        audio=self.root/(sheet.stem+".wav")
        with wave.open(str(audio),"wb") as w:
            w.setparams((1,3,48000,0,"NONE","not compressed"))
            tone=(1500000).to_bytes(3,"little",signed=True)
            w.writeframesraw(b"\0"*3*9600)
            for duration in segments:
                w.writeframesraw(tone*round(duration*48000))
                w.writeframesraw(b"\0"*3*28800)
        pcm=analyze_pcm(audio)
        lines=read_script(sheet)
        snap=free_takes(pcm.levels,pcm.step,pcm.duration) if free else Snapshot.initial(auto_fit(lines,pcm.levels,pcm.step,pcm.duration).reviews)
        data=dict(script=sheet,audio=audio,lines=lines,inputs={"script":str(sheet),"audio":str(audio),"character":""},
                  hashes={"script":fingerprint(sheet),"audio":fingerprint(audio)},duration=pcm.duration,summary="Synthetic",original=snap)
        return data,snap

    def test_complete_production_and_incremental_revision(self):
        report=overview(self.doc,self.path,True)
        folder=self.root/"batches"
        folder.mkdir()
        sheets=create_batches(folder,recording_entries(worklist(self.doc,report)),by_character=False)
        self.assertEqual(len(sheets),1)
        data,snap=self.recording(sheets[0],[.65,.85])
        snap=snap.mark(0,"Approved").mark(1,"Approved")
        doc,key=put_session(self.doc,self.path,data,snap,"")
        save_game(self.path,doc,expected=self.doc)
        data=open_session(self.path,load_game(self.path),key)
        doc,written,_=deliver(doc,self.path,data,data["history"].current,self.speech,self.lines)
        self.assertEqual(len(written),2)
        save_game(self.path,doc)
        self.assertEqual([e.verification for e in overview(doc,self.path,True).inventory.entries],["Verified export"]*2)
        newer=[replace(self.lines[0],text="The train has arrived"),self.lines[1]]
        self.master.write_text(script_html(newer),encoding="utf-8")
        revised=import_revision(doc,newer)
        items=worklist(revised,overview(revised,self.path,True))
        self.assertEqual([item.line.id for item in items],["1"])
        self.assertEqual([e.line.id for e in recording_entries(items)],["1"])
        self.assertIn("Outdated receipt",items[0].reasons)
        with self.assertRaises(ValueError):deliver(revised,self.path,data,data["history"].current,self.speech,newer)
        # Re-record into a new session, protect the old WAV until explicitly archived.
        sheet=self.root/"revision.html"
        sheet.write_text(script_html(newer[:1]),encoding="utf-8")
        new_data,new_snap=self.recording(sheet,[.7],free=True)
        assigned=apply_suggestions(new_snap,new_data["lines"],{0:newer[0].text},[0]).mark(0,"Approved")
        revised,new_key=put_session(revised,self.path,new_data,assigned,"")
        new_data["game_session_id"]=new_key
        with self.assertRaises(FileExistsError):deliver(revised,self.path,new_data,assigned,self.speech,newer)
        archive=self.root/"old.wav"
        written[0].replace(archive)
        final,_,_=deliver(revised,self.path,new_data,assigned,self.speech,newer)
        final=acknowledge(final,["1"])
        save_game(self.path,final)
        self.assertEqual(worklist(final,overview(final,self.path,True)),())
        self.assertEqual(len(load_game(self.path)["sessions"]),2)
        self.assertTrue(archive.exists())

    def test_stale_save_and_recovery(self):
        data,snap=self.recording(self.master,[.6,.7])
        write_recovery(self.path,self.doc,data,snap,"")
        recovered,key=read_recovery(self.path)
        self.assertEqual(open_session(self.path,recovered,key)["history"].current,snap)
        changed={**self.doc,"name":"Other editor"}
        save_game(self.path,changed,expected=self.doc)
        with self.assertRaises(ValueError):save_game(self.path,recovered,expected=self.doc)
        self.assertEqual(load_game(self.path),changed)
        with self.assertRaises(ValueError):read_recovery(self.path)

    def test_changed_checksum_enters_worklist(self):
        data,snap=self.recording(self.master,[.6,.7])
        snap=snap.mark(0,"Approved").mark(1,"Approved")
        doc,key=put_session(self.doc,self.path,data,snap,"")
        data["game_session_id"]=key
        doc,written,_=deliver(doc,self.path,data,snap,self.speech,self.lines)
        with wave.open(str(written[0]),"wb") as w:
            w.setparams((1,2,8000,0,"NONE","not compressed"))
            w.writeframes(b"\0\0"*100)
        items=worklist(doc,overview(doc,self.path,True))
        self.assertEqual(len(items),1)
        self.assertIn("Checksum differs",items[0].reasons)
        self.assertEqual(recording_entries(items),[])


if __name__=="__main__":
    unittest.main()
