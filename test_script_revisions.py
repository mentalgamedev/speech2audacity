from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from speech2audacity import Line,Region
from game_project import new_game,save_game,load_game,set_language_target,remove_language_target,Coverage,Overview
from production import Entry,Inventory,create_batches,script_html
from script_revisions import (compare_scripts,capture_revision,import_revision,saved_revision,acknowledge,
                              revision_status,worklist,recording_entries,incompatible_exports)


class RevisionTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.path=self.root/"Game.s4g"
        self.a=Line("1","A","Hello","A1","Resources/Speech/A1")
        self.b=Line("2","B","Goodbye","B2","Resources/Speech/B2")
        self.c=Line("3","B","Again","B3","Resources/Speech/B3")
        self.doc=capture_revision(new_game("Game",self.path),[self.a,self.b])

    def test_compare_ids_and_order(self):
        self.assertEqual(compare_scripts([self.a,self.b],[self.b,self.a]),())
        updated=replace(self.a,text="Hello again",character="C",name="C1",resource_path="Resources/Speech/C1")
        changes=compare_scripts([self.a,self.b],[updated,self.c])
        self.assertEqual(changes[0].reasons,("Dialogue changed","Speaker changed","Filename changed","Resource path changed"))
        self.assertEqual(changes[1].reasons,("Added",))
        self.assertEqual(changes[2].reasons,("Removed",))
        with self.assertRaises(ValueError):compare_scripts([self.a],[self.a,replace(self.b,id=self.a.id)])

    def test_pending_survives_revisions_and_reopen(self):
        a=replace(self.a,text="Revised")
        doc=import_revision(self.doc,[a,self.b])
        doc=import_revision(doc,[a,self.b,self.c])
        self.assertEqual(saved_revision(doc)["pending"],{"1":["Dialogue changed"],"3":["Added"]})
        save_game(self.path,doc,create=True)
        loaded=load_game(self.path)
        self.assertEqual(saved_revision(loaded),saved_revision(doc))
        resolved=acknowledge(loaded,["1"])
        self.assertEqual(saved_revision(resolved)["pending"],{"3":["Added"]})
        self.assertIn("1",saved_revision(loaded)["pending"])

    def test_removed_and_reintroduced(self):
        changed=import_revision(self.doc,[replace(self.a,text="Revised"),self.b])
        removed=import_revision(changed,[self.b])
        self.assertNotIn("1",saved_revision(removed)["pending"])
        restored=import_revision(removed,[self.a,self.b])
        self.assertEqual(saved_revision(restored)["pending"]["1"],["Added"])

    def test_changed_existing_file_and_approved_take(self):
        a=replace(self.a,text="Revised")
        doc=import_revision(self.doc,[a,self.b])
        report=Overview((Coverage(a,0,0,1),Coverage(self.b,1,1,0)),
                        Inventory((Entry(a,"Present","Exists"),Entry(self.b,"Missing","Absent")),(),self.root),
                        "Master",(),())
        items=worklist(doc,report)
        self.assertEqual([x.action for x in items],["Record / re-record","Use / verify approved take"])
        self.assertEqual([e.line for e in recording_entries(items)],[a])
        sheets=create_batches(self.root,recording_entries(items))
        from speech2audacity import read_script
        self.assertEqual(read_script(sheets[0]),[a])

    def test_asset_only_and_stale_baseline(self):
        a=replace(self.a,resource_path="Resources/Speech/Sub/A1")
        doc=import_revision(self.doc,[a,self.b])
        report=Overview((Coverage(a,0,0,0),Coverage(self.b,0,0,0)),None,"Master",(),())
        items=worklist(doc,report)
        self.assertEqual(items[0].action,"Check / relocate existing audio")
        self.assertEqual(recording_entries(items),[])
        self.assertEqual(len(recording_entries(items,True)),1)
        with self.assertRaises(ValueError):worklist(self.doc,report)
        self.assertIn("differs",revision_status(self.doc,[a,self.b])[0])

    def test_language_isolation_and_removal(self):
        doc=set_language_target(self.doc,self.path,"German",str(self.root/"de.html"),str(self.root/"Speech"))
        doc=capture_revision(doc,[replace(self.a,text="Hallo")],"German")
        doc=import_revision(doc,[replace(self.a,text="Guten Tag")],"German")
        self.assertEqual(saved_revision(doc)["pending"],{})
        self.assertEqual(saved_revision(doc,"German")["pending"],{"1":["Dialogue changed"]})
        self.assertIsNone(saved_revision(remove_language_target(doc,"German"),"German"))

    def test_obsolete_exports(self):
        regions=[Region(0,1,"A1"),Region(1,2,"B2")]
        self.assertEqual(incompatible_exports([self.a,self.b],[self.a,self.b],regions),())
        self.assertEqual(incompatible_exports([replace(self.a,text="Revised"),self.b],[self.a,self.b],regions),("A1",))
        self.assertEqual(incompatible_exports([self.a],[self.a,self.b],regions),("B2",))
        self.assertEqual(incompatible_exports([replace(self.a,resource_path="Resources/New/A1"),self.b],[self.a,self.b],regions),("A1",))


if __name__=="__main__":
    unittest.main()
