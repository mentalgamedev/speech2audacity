import csv
import tempfile
import threading
import unittest
from pathlib import Path
import wave

from alignment import Review
from project import Snapshot
from quality import QualitySettings,inspect_audio,write_quality_csv,Cancelled
from speech2audacity import Line,Region


class QualityTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.path=self.root/"source.wav"

    def audio(self,values,width=2,rate=1000,channels=1):
        raw=b"".join((x+128).to_bytes(1,"little") if width==1 else x.to_bytes(width,"little",signed=True) for x in values)
        with wave.open(str(self.path),"wb") as w:
            w.setparams((channels,width,rate,0,"NONE","not compressed"))
            w.writeframes(raw)

    def snapshot(self,bounds):
        lines=[Line(str(i),"Actor","Synthetic",f"Actor{i}") for i in range(len(bounds))]
        snap=Snapshot.initial(Review(Region(a,b,line.name),()) for (a,b),line in zip(bounds,lines))
        return snap,lines

    def test_exact_rails_all_widths_and_stereo(self):
        for width in (1,2,3,4):
            with self.subTest(width=width):
                scale=2**(width*8-1)
                self.audio([-scale,scale-1,0,1]*500,width=width,channels=2)
                snap,lines=self.snapshot([(0,1)])
                report=inspect_audio(self.path,snap,lines)
                self.assertEqual(report.recording.rail_samples,1000)
                self.assertEqual(report.takes[0].metrics.rail_samples,1000)
                self.assertAlmostEqual(report.recording.peak,0)
                self.assertEqual(report.recording.sample_count,2000)

    def test_quiet_internal_silence_and_edges(self):
        self.audio([700]*200+[0]*800+[700]*200)
        snap,lines=self.snapshot([(0,1.2)])
        r=inspect_audio(self.path,snap,lines)
        t=r.takes[0]
        self.assertIn("Quiet active audio",t.flags)
        self.assertIn("Long internal silence",t.flags)
        self.assertIn("Activity at region edge",t.flags)
        self.assertAlmostEqual(t.metrics.internal_silence,.8)
        self.assertAlmostEqual(t.metrics.quiet_fraction,2/3)
        self.assertLess(t.metrics.rms,t.metrics.active_rms)

    def test_level_difference_with_same_character(self):
        self.audio([4000]*1000+[4000]*1000+[12000]*1000)
        snap,lines=self.snapshot([(0,1),(1,2),(2,3)])
        r=inspect_audio(self.path,snap,lines)
        self.assertAlmostEqual(r.takes[0].level_difference,0)
        self.assertIn("Level differs from character median",r.takes[2].flags)
        self.assertGreater(r.takes[2].level_difference,8)
        snap=snap.mark(2,"Missing")
        self.assertIsNone(inspect_audio(self.path,snap,lines).takes[0].level_difference)

    def test_whole_recording_includes_unassigned_gaps(self):
        self.audio([0]*100+[32767]*100+[1000]*100)
        snap,lines=self.snapshot([(.2,.3)])
        report=inspect_audio(self.path,snap,lines)
        self.assertEqual(report.recording.rail_samples,100)
        self.assertEqual(report.takes[0].metrics.rail_samples,0)
        self.assertEqual(report.recording.sample_count,300)
        self.assertIn("Unexpected sample rate: 1000 (target 48000)",report.flags)

    def test_noise_proxy_and_silent_audio(self):
        snap,lines=self.snapshot([(0,1)])
        self.audio([700]*1000)
        self.assertTrue(any("Quiet-window" in f for f in inspect_audio(self.path,snap,lines).flags))
        self.audio([0]*1000)
        r=inspect_audio(self.path,snap,lines)
        self.assertIn("No activity above threshold",r.takes[0].flags)
        self.assertIsNone(r.recording.active_rms)

    def test_cancellation_and_no_overwrite(self):
        self.audio([0]*1000)
        snap,lines=self.snapshot([(0,1)])
        cancel=threading.Event()
        cancel.set()
        with self.assertRaises(Cancelled):inspect_audio(self.path,snap,lines,cancel=cancel)
        report=inspect_audio(self.path,snap,lines)
        out=self.root/"report.csv"
        write_quality_csv(out,report)
        with out.open(encoding="utf-8-sig",newline="") as handle:
            rows=list(csv.DictReader(handle))
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[1]["Filename"],"Actor0")
        with self.assertRaises(FileExistsError):write_quality_csv(out,report)

    def test_invalid_settings_and_subsample_region(self):
        with self.assertRaises(ValueError):QualitySettings(activity=-10,quiet_speech=-30)
        with self.assertRaises(ValueError):QualitySettings(near_peak=float("nan"))
        self.audio([0]*1000)
        snap,lines=self.snapshot([(0,.0001)])
        self.assertIsNone(inspect_audio(self.path,snap,lines).takes[0].metrics)


if __name__=="__main__":
    unittest.main()
