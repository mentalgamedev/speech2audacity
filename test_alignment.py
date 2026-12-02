import unittest

from alignment import auto_fit, assess, manual_fit
from speech2audacity import Line, Region


def line(i, text):
    return Line(str(i), "Speaker", text, f"Speaker{i}")


class AutoTests(unittest.TestCase):
    def test_auto_fits_quiet_recording(self):
        lines = [line(1,"Hello"), line(2,"A longer sentence here"), line(3,"Bye")]
        levels = [-100]*10+[-48]*35+[-100]*30+[-47]*75+[-100]*30+[-48]*35+[-100]*10
        result = auto_fit(lines,levels,.02,len(levels)*.02)
        self.assertEqual([r.name for r in result.regions],["Speaker1","Speaker2","Speaker3"])
        self.assertAlmostEqual(result.regions[1].start,1.4,delta=.04)
        self.assertTrue(all(a.end<=b.start for a,b in zip(result.regions,result.regions[1:])))
        self.assertGreaterEqual(result.alternatives,1)

    def test_insufficient_gaps_never_fabricates(self):
        with self.assertRaisesRegex(ValueError,"segmentation"):
            auto_fit([line(1,"Hello"),line(2,"Bye")],[-15]*100,.02,2)

    def test_silence_rejected(self):
        with self.assertRaisesRegex(ValueError,"no detectable sound"):
            auto_fit([line(1,"Hello")],[-120]*100,.02,2)

    def test_manual_remains_available(self):
        result=manual_fit([line(1,"Hello")],[-100]*10+[-20]*30+[-100]*10,.02,1)
        self.assertEqual(result.alternatives,1)
        self.assertAlmostEqual(result.regions[0].start,.1,delta=.02)

    def test_alternative_flag(self):
        lines=[line(1,"Hello"),line(2,"Bye")]
        regions=[Region(0,1,"Speaker1"),Region(1.4,2.4,"Speaker2")]
        alt=[Region(0,1.4,"Speaker1"),Region(1.8,2.4,"Speaker2")]
        reviews=assess(lines,regions,[-20]*120,.02,-40,.18,[alt])
        self.assertTrue(all("Alternative boundaries" in r.flags for r in reviews))


if __name__=="__main__":
    unittest.main()
