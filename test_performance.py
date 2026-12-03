import random
import tempfile
import unittest
from pathlib import Path
import wave
from unittest.mock import patch

from alignment import auto_fit
from audio_tools import analyze_pcm, cached_pcm, read_peaks
from speech2audacity import Line,rms_frames,fit_regions
from benchmark_reference import auto_fit as reference_auto,fit_regions as reference_fit


class PerformanceEquivalenceTests(unittest.TestCase):
    def test_pcm_matches_legacy(self):
        rng=random.Random(15)
        with tempfile.TemporaryDirectory() as folder:
            for width in (1,2,3,4):
                for channels in (1,2):
                    with self.subTest(width=width,channels=channels):
                        path=Path(folder)/"audio.wav"
                        # Cross a read chunk, with deliberately unaligned trailing buckets.
                        count=66007
                        limit=2**(width*8-1)
                        values=[rng.randrange(-limit,limit) for _ in range(count*channels)]
                        raw=b"".join((x+128).to_bytes(1,"little") if width==1
                                     else x.to_bytes(width,"little",signed=True) for x in values)
                        with wave.open(str(path),"wb") as w:
                            w.setparams((channels,width,11025,0,"NONE","not compressed"))
                            w.writeframes(raw)
                        expected=rms_frames(path)
                        peaks=read_peaks(path)
                        actual=analyze_pcm(path)
                        self.assertEqual((actual.levels,actual.step,actual.duration),expected)
                        self.assertEqual((actual.peaks.low,actual.peaks.high,actual.peaks.step),
                                         (peaks.low,peaks.high,peaks.step))

    def test_alignment_matches_reference(self):
        rng=random.Random(48)
        for n in (1,8,37):
            for attempt in range(5):
                lines=[Line(str(i),"Actor","word "*rng.randrange(1,8),f"Actor{i}") for i in range(n)]
                levels=[-90.]*10
                for i in range(n):
                    levels.extend([-15.]*rng.randrange(10,55))
                    if i%3==0:
                        levels.extend([-65.]*8+[-25.]*10)
                    levels.extend([-90.]*rng.randrange(20,50))
                step=.02
                duration=len(levels)*step
                self.assertEqual(auto_fit(lines,levels,step,duration),reference_auto(lines,levels,step,duration))
                self.assertEqual(fit_regions(lines,levels,step,duration),reference_fit(lines,levels,step,duration))

    def test_hash_keyed_cache(self):
        cached=object()
        previous={"hashes":{"audio":"same"},"pcm":cached}
        with patch("audio_tools.analyze_pcm",return_value="new") as reader:
            self.assertEqual(cached_pcm("other-path.wav","same",previous),(cached,True))
            reader.assert_not_called()
            self.assertEqual(cached_pcm("other-path.wav","changed",previous),("new",False))
            reader.assert_called_once_with("other-path.wav")


if __name__=="__main__":
    unittest.main()
