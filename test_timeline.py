from dataclasses import dataclass
from pathlib import Path
import tempfile
import unittest

from timeline import View, drag_bounds, load_settings, save_settings


@dataclass
class Region:
    start: float
    end: float


class TimelineTests(unittest.TestCase):
    def test_zoom_anchor(self):
        v=View.full(100)
        z=v.zoom(2,.25)
        self.assertAlmostEqual(z.span,50)
        self.assertAlmostEqual(z.at(.25),v.at(.25))
        self.assertEqual(z.move(100).start,50)
        self.assertEqual(z.move(-1).start,0)

    def test_short_recording_and_zoom_out(self):
        v=View.full(.1)
        self.assertEqual(v.zoom(4),v)
        self.assertEqual(v.zoom(.1),v)

    def test_reveal(self):
        v=View(0,10,100)
        self.assertEqual(v.reveal(2,3),v)
        r=v.reveal(50,52)
        self.assertLessEqual(r.start,50)
        self.assertGreaterEqual(r.start+r.span,52)

    def test_drag_clamps(self):
        regions=[Region(0,1),Region(2,3),Region(4,5)]
        self.assertEqual(drag_bounds(regions,1,"start",.2,5),(1,3))
        self.assertEqual(drag_bounds(regions,1,"end",9,5),(2,4))
        self.assertAlmostEqual(drag_bounds(regions,1,"start",9,5)[0],2.98)
        self.assertAlmostEqual(drag_bounds(regions,1,"end",0,5)[1],2.02)

    def test_preferences_roundtrip_and_invalid_json(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"nested"/"settings.json"
            self.assertEqual(load_settings(p),{})
            save_settings({"mode":"Automatic","script":"München.html"},p)
            self.assertEqual(load_settings(p)["script"],"München.html")
            p.write_text("invalid")
            self.assertEqual(load_settings(p),{})


if __name__=="__main__":
    unittest.main()
