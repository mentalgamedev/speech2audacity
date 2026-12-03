import tempfile
import unittest
from pathlib import Path
import wave
import csv

from speech2audacity import Line, read_script
from production import scan, create_batches, write_report, script_html


def wav(path,frames=80):
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,8000,0,"NONE","not compressed"))
        w.writeframes(b"\0\0"*frames)


class ProductionTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.lines=[Line("91","A","Hello & goodbye","A91"),
                    Line("3","B","Right","B3"),
                    Line("22","A","<sigh>","A22"),
                    Line("4","B","Again","B4")]

    def test_statuses_and_orphans(self):
        wav(self.root/"A91.wav")
        (self.root/"B3.wav").write_bytes(b"bad")
        wav(self.root/"A22.wav")
        (self.root/"A22.ogg").write_bytes(b"other")
        wav(self.root/"old.wav")
        (self.root/"A91.wav.meta").write_text("ignored")
        inv=scan(self.lines,self.root)
        self.assertEqual([e.status for e in inv.entries],["Present","Check","Duplicate","Missing"])
        self.assertEqual(inv.summary(),{"Present":1,"Missing":1,"Check":1,"Duplicate":1})
        self.assertEqual([p.name for p in inv.orphans],["old.wav"])
        self.assertEqual(inv.summary("A")["Present"],1)
        self.assertEqual([e.line.name for e in inv.select("B","Missing")],["B4"])
        self.assertEqual([e.line.name for e in inv.select(query="goodbye")],["A91"])

    def test_nested_and_case_mismatch(self):
        wav(self.root/"a91.wav")
        sub=self.root/"language"
        sub.mkdir()
        wav(sub/"B3.wav")
        self.assertEqual([e.status for e in scan(self.lines,self.root).entries[:2]],["Check","Missing"])
        self.assertEqual([e.status for e in scan(self.lines,self.root,True).entries[:2]],["Check","Check"])

    def test_invalid_empty_and_truncated_wav(self):
        wav(self.root/"A91.wav",0)
        path=self.root/"B3.wav"
        wav(path)
        path.write_bytes(path.read_bytes()[:-2])
        self.assertEqual([e.status for e in scan(self.lines,self.root).entries[:2]],["Check","Check"])

    def test_batches_roundtrip_and_no_overwrite(self):
        inv=scan(self.lines,self.root)
        out=self.root/"batches"
        out.mkdir()
        paths=create_batches(out,inv.entries,1,True)
        got=[read_script(p)[0] for p in paths]
        self.assertEqual(got,[self.lines[i] for i in (0,2,1,3)])
        with self.assertRaises(FileExistsError):create_batches(out,inv.entries,1,True)
        mixed=self.root/"mixed"
        mixed.mkdir()
        paths=create_batches(mixed,inv.entries,2,False)
        self.assertEqual([line for p in paths for line in read_script(p)],self.lines)

    def test_report_and_formula_safety(self):
        lines=[Line("1","A","=1+1","A1")]
        wav(self.root/"orphan.wav")
        inv=scan(lines,self.root)
        target=self.root/"report.csv"
        write_report(target,inv)
        with target.open(encoding="utf-8-sig",newline="") as handle:
            rows=list(csv.DictReader(handle))
        self.assertEqual(rows[0]["Dialogue"],"'=1+1")
        self.assertEqual(rows[1]["Status"],"Orphan")
        with self.assertRaises(FileExistsError):write_report(target,inv)

    def test_nonwav_requires_check(self):
        (self.root/"A91.ogg").write_bytes(b"audio")
        self.assertEqual(scan(self.lines,self.root).entries[0].status,"Check")


if __name__=="__main__":
    unittest.main()
