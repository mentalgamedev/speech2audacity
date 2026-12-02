import math
from pathlib import Path
import struct
import tempfile
import unittest
import wave

from speech2audacity import Line, align, estimate, fit_regions, read_script, write_labels


def table(id, actor, text, name):
    return f"<table><tr><td>Line ID:</td><td>{id}</td></tr><tr><td>Character:</td><td>{actor}</td></tr><tr><td>Line text:</td><td>{text}</td></tr><tr><td>Audio file:</td><td>Resources/Speech/{name}</td></tr></table>"


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.script = self.folder / "script.html"
        self.script.write_text(table(99, "A", "<i>Sigh</i>", "A99") +
            table(3, "B", "Hello &amp; goodbye", "B3") +
            table(2, "A", "Right", "A2"), encoding="utf-8")

    def test_parser(self):
        lines = read_script(self.script)
        self.assertEqual([x.name for x in lines], ["A99", "B3", "A2"])
        self.assertEqual(lines[0].text, "Sigh")
        self.assertEqual(lines[1].text, "Hello & goodbye")
        self.assertEqual(len(read_script(self.script, "a")), 2)

    def test_duplicates(self):
        self.script.write_text(table(1, "A", "One", "Same")+table(2, "B", "Two", "same"))
        with self.assertRaises(ValueError):
            read_script(self.script)

    def test_estimate_and_export(self):
        labels = estimate(read_script(self.script), duration=10)
        self.assertAlmostEqual(labels[-1].end, 10)
        target = self.folder/"labels.txt"
        write_labels(target, labels)
        self.assertEqual(target.read_text().splitlines()[0].split("\t")[-1], "A99")
        with self.assertRaises(FileExistsError):
            write_labels(target, labels)

    def test_audio_alignment(self):
        audio = self.folder/"test.wav"
        rate = 8000
        with wave.open(str(audio), "wb") as w:
            w.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            for length, volume in [(0.2,0),(0.7,10000),(0.6,0),(1.2,10000),
                                   (0.6,0),(0.7,10000),(0.2,0)]:
                w.writeframes(b"".join(struct.pack("<h", round(volume*math.sin(i*0.2)))
                                      for i in range(round(length*rate))))
        regions, warnings = align(read_script(self.script), audio)
        self.assertEqual([r.name for r in regions], ["A99", "B3", "A2"])
        self.assertAlmostEqual(regions[0].start, 0.10, delta=0.03)
        self.assertAlmostEqual(regions[0].end, 1.05, delta=0.03)
        self.assertAlmostEqual(regions[1].start, 1.40, delta=0.03)
        self.assertTrue(all(a.end <= b.start for a,b in zip(regions, regions[1:])))
        self.assertTrue(warnings)

    def test_insufficient_gaps(self):
        with self.assertRaisesRegex(ValueError, "possible gaps"):
            fit_regions(read_script(self.script), [-10]*100, 0.02, 2)

    def test_silence(self):
        with self.assertRaisesRegex(ValueError, "No speech"):
            fit_regions(read_script(self.script), [-100]*100, 0.02, 2)

    def test_extra_gap(self):
        lines = [Line("1","A","one two three four five six","A1"), Line("2","B","yes","B2")]
        levels = [-10]*30+[-90]*10+[-10]*30+[-90]*35+[-10]*20
        regions, _ = fit_regions(lines, levels, 0.02, len(levels)*0.02)
        self.assertEqual(len(regions), 2)
        self.assertGreater(regions[1].start, 1.4)


if __name__ == "__main__":
    unittest.main()
