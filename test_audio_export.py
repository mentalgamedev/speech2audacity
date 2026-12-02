from dataclasses import dataclass
from pathlib import Path
import tempfile
import unittest
import wave

from audio_export import edit_region, export_wavs, preview_wav


@dataclass(frozen=True)
class Region:
    start: float
    end: float
    name: str


class AudioExportTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.wav=self.root/"recording.wav"
        self.out=self.root/"output"
        self.out.mkdir()
        self.samples=b"".join(i.to_bytes(3,"little",signed=True) for i in range(40))
        with wave.open(str(self.wav),"wb") as w:
            w.setparams((2,3,10,0,"NONE","not compressed"))
            w.writeframes(self.samples)
        self.regions=[Region(0.1,0.5,"Speaker A1"),Region(1.0,1.8,"Speaker B2")]

    def test_lossless_stereo_24_bit(self):
        paths=export_wavs(self.wav,self.out,self.regions)
        self.assertEqual([p.name for p in paths],["Speaker A1.wav","Speaker B2.wav"])
        for path,first,last in zip(paths,[1,10],[5,18]):
            with wave.open(str(path),"rb") as r:
                self.assertEqual((r.getnchannels(),r.getsampwidth(),r.getframerate()),(2,3,10))
                self.assertEqual(r.readframes(r.getnframes()),self.samples[first*6:last*6])

    def test_preflight_existing_file(self):
        existing=self.out/"speaker b2.WAV"
        existing.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            export_wavs(self.wav,self.out,self.regions)
        self.assertEqual(list(self.out.iterdir()),[existing])
        self.assertEqual(existing.read_bytes(),b"keep")

    def test_overlap_preflight(self):
        with self.assertRaises(ValueError):
            export_wavs(self.wav,self.out,[Region(0,1,"A"),Region(.8,2,"B")])
        self.assertEqual(list(self.out.iterdir()),[])

    def test_invalid_filename(self):
        with self.assertRaises(ValueError):
            export_wavs(self.wav,self.out,[Region(0,1,"../escape")])
        self.assertEqual(list(self.out.iterdir()),[])

    def test_preview_16_bit(self):
        target=self.root/"preview.wav"
        preview_wav(self.wav,target,self.regions[0])
        with wave.open(str(target),"rb") as r:
            self.assertEqual((r.getnchannels(),r.getsampwidth(),r.getnframes()),(2,2,4))
            self.assertEqual(r.readframes(4),b"\0"*16)

    def test_boundary_edit(self):
        updated=edit_region(self.regions,0,.2,.9,2)
        self.assertEqual(updated[0],Region(.2,.9,"Speaker A1"))
        self.assertEqual(self.regions[0],Region(.1,.5,"Speaker A1"))
        with self.assertRaises(ValueError):
            edit_region(self.regions,0,.2,1.1,2)


if __name__=="__main__":
    unittest.main()
