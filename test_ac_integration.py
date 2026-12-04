from pathlib import Path
import tempfile
import unittest
import wave

from speech2audacity import Line,read_script
from production import script_html
from ac_integration import expected_resource,scan_ac
from game_project import new_game,set_language_target,remove_language_target,language_targets,save_game,load_game,overview


class ACIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.speech=self.root/"Assets"/"Game"/"Resources"/"Speech"
        self.speech.mkdir(parents=True)
        self.line=Line("1","A","Synthetic","A1","Resources/Speech/Actor/A1")

    def wav(self,path):
        path.parent.mkdir(parents=True,exist_ok=True)
        with wave.open(str(path),"wb") as w:
            w.setparams((1,2,8000,0,"NONE","not compressed"))
            w.writeframes(b"\0\0"*80)
        return path

    def test_roundtrip_full_path(self):
        p=self.root/"sheet.html"
        p.write_text(script_html([self.line]),encoding="utf-8")
        self.assertEqual(read_script(p),[self.line])
        self.assertEqual(expected_resource(self.line),"Speech/Actor/A1")

    def test_exact_nested_match_and_unrelated_namesake(self):
        correct=self.wav(self.speech/"Actor"/"A1.wav")
        other=self.wav(self.speech/"German"/"A1.wav")
        report=scan_ac([self.line],self.speech)
        self.assertEqual(report.entries[0].status,"Present")
        self.assertEqual(report.entries[0].files,(correct.resolve(),))
        self.assertEqual(report.orphans,(other.resolve(),))

    def test_wrong_path_case_and_duplicate(self):
        wrong=self.wav(self.speech/"wrong"/"A1.wav")
        self.assertEqual(scan_ac([self.line],self.speech).entries[0].status,"Check")
        wrong.unlink()
        self.wav(self.speech/"Actor"/"a1.wav")
        self.assertEqual(scan_ac([self.line],self.speech).entries[0].status,"Check")
        (self.speech/"Actor"/"a1.wav").unlink()
        self.wav(self.speech/"Actor"/"A1.wav")
        (self.speech/"Actor"/"A1.ogg").write_bytes(b"synthetic")
        self.assertEqual(scan_ac([self.line],self.speech).entries[0].status,"Duplicate")

    def test_outside_resources_and_unsafe_path(self):
        staging=self.root/"staging"
        self.wav(staging/"Actor"/"A1.wav")
        self.assertEqual(scan_ac([self.line],staging).entries[0].status,"Check")
        unsafe=Line("1","A","Synthetic","A1","Resources/Speech/../A1")
        self.assertIsNone(expected_resource(unsafe))
        self.assertEqual(scan_ac([unsafe],staging).entries[0].status,"Check")

    def test_filename_fallback_and_missing(self):
        self.wav(self.speech/"A1.wav")
        bare=Line("1","A","Synthetic","A1")
        self.assertEqual(scan_ac([bare],self.speech).entries[0].status,"Present")
        self.assertEqual(scan_ac([self.line],self.speech).entries[0].status,"Check")
        self.assertEqual(scan_ac([Line("2","B","Synthetic","B2","Resources/Speech/B2")],self.speech).entries[0].status,"Missing")

    def test_separate_language_targets(self):
        master=self.root/"original.html"
        master.write_text(script_html([self.line]),encoding="utf-8")
        translated=Line("1","A","Synthetic translation","A1","Resources/Speech/German/A1")
        german=self.root/"german.html"
        german.write_text(script_html([translated]),encoding="utf-8")
        de=self.speech/"German"
        self.wav(de/"A1.wav")
        p=self.root/"Game.s4g"
        doc=new_game("Game",p,{"master":str(master),"speech":str(self.speech)})
        doc=set_language_target(doc,p,"German",str(german),str(de))
        save_game(p,doc,create=True)
        loaded=load_game(p)
        self.assertIn("German",language_targets(loaded,p))
        self.assertEqual(overview(loaded,p,True).inventory.entries[0].status,"Check")
        r=overview(loaded,p,True,"German")
        self.assertEqual(r.inventory.entries[0].status,"Present")
        self.assertEqual(r.rows[0].line.text,"Synthetic translation")
        self.assertEqual(r.rows[0].approved,0)
        self.assertEqual(language_targets(remove_language_target(loaded,"German"),p),{})

    def test_legacy_game_without_language_targets(self):
        p=self.root/"old.s4g"
        doc=new_game("Old",p)
        del doc["language_targets"]
        save_game(p,doc,create=True)
        self.assertEqual(language_targets(load_game(p),p),{})


if __name__=="__main__":
    unittest.main()
