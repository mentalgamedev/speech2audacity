import tempfile
import unittest
from pathlib import Path
import wave
import struct
from audio_tools import read_peaks,snap_time,ExportOptions,export_processed
from speech2audacity import Region


class AudioToolsTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.source=self.root/"source.wav"
        self.out=self.root/"out"
        self.out.mkdir()
        self.raw=struct.pack("<hh",12000,-4000)*100
        with wave.open(str(self.source),"wb") as w:
            w.setparams((2,2,100,0,"NONE","not compressed"))
            w.writeframes(self.raw)
        self.regions=[Region(0,.5,"A1"),Region(.5,1,"A2")]

    def test_signed_peaks(self):
        p=read_peaks(self.source)
        lo,hi=next(iter(p.columns(0,1,1)))
        self.assertAlmostEqual(lo,-4000/32768)
        self.assertAlmostEqual(hi,12000/32768)

    def test_snap(self):
        levels=[-10]*10+[-80]*4+[-10]*10
        self.assertAlmostEqual(snap_time(.19,levels,.02,radius=.1,edge="start"),.22)
        self.assertAlmostEqual(snap_time(.19,levels,.02,radius=.1,edge="end"),.20)
        self.assertEqual(snap_time(.05,levels,.02,radius=.01),.05)

    def test_default_lossless(self):
        result=export_processed(self.source,self.out,self.regions)
        self.assertEqual(len(result.written),2)
        with wave.open(str(self.out/"A1.wav"),"rb") as w:
            self.assertEqual(w.readframes(50),self.raw[:200])
            self.assertEqual((w.getsampwidth(),w.getnchannels(),w.getframerate()),(2,2,100))

    def test_mono_fade_and_depth(self):
        export_processed(self.source,self.out,self.regions,ExportOptions(True,24,50))
        with wave.open(str(self.out/"A1.wav"),"rb") as w:
            self.assertEqual((w.getsampwidth(),w.getnchannels(),w.getframerate()),(3,1,100))
            data=w.readframes(50)
            self.assertEqual(data[:3],b"\0"*3)
            self.assertEqual(data[-3:],b"\0"*3)
            self.assertEqual(int.from_bytes(data[30:33],"little",signed=True),4000*256)

    def test_existing_policies(self):
        existing=self.out/"A1.wav"
        existing.write_bytes(b"old")
        with self.assertRaises(FileExistsError):
            export_processed(self.source,self.out,self.regions)
        self.assertEqual(list(self.out.iterdir()),[existing])
        result=export_processed(self.source,self.out,self.regions,ExportOptions(existing="skip"))
        self.assertEqual(len(result.skipped),1)
        self.assertEqual(existing.read_bytes(),b"old")
        result=export_processed(self.source,self.out,self.regions,ExportOptions(existing="replace"))
        self.assertEqual(len(result.replaced),2)
        with wave.open(str(existing),"rb") as w:
            self.assertEqual(w.getnframes(),50)

    def test_never_replace_source(self):
        with self.assertRaises(ValueError):
            export_processed(self.source,self.root,[Region(0,.5,"source")],ExportOptions(existing="replace"))
        with wave.open(str(self.source),"rb") as w:
            self.assertEqual(w.getnframes(),100)


if __name__=="__main__":
    unittest.main()
