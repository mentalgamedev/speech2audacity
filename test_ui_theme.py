"""Headless tests for presentation data and non-destructive review filtering."""
import unittest
from ui_theme import palette_for,review_matches,time_label,FILTERS


class UiThemeTests(unittest.TestCase):
    def match(self,**changes):
        args=dict(state="Unreviewed",assignment_count=1,unassigned=False,flags=(),
                  query="",filename="Actor123",dialogue="Check the timetable",character="Actor")
        args.update(changes)
        return review_matches(**args)

    def test_theme_fallback_and_contrast(self):
        def luminance(c):
            channels=[int(c[i:i+2],16)/255 for i in (1,3,5)]
            return sum(w*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4)
                       for w,x in zip((.2126,.7152,.0722),channels))
        def contrast(a,b):
            x,y=sorted((luminance(a),luminance(b)))
            return (y+.05)/(x+.05)
        for name in ("Dark","Light"):
            p=palette_for(name)
            for foreground,background in ((p.text,p.background),(p.text,p.field),
                                          (p.muted,p.background),(p.good,p.field),
                                          (p.warning,p.field),(p.danger,p.field),
                                          (p.selected_text,p.selected),(p.accent_text,p.accent)):
                self.assertGreaterEqual(contrast(foreground,background),4.5,(name,foreground,background))
        self.assertEqual(palette_for("unknown"),palette_for("Dark"))

    def test_review_filters(self):
        self.assertTrue(self.match(query="actor timeTABLE"))
        self.assertFalse(self.match(query="absent"))
        self.assertFalse(self.match(mode="Approved"))
        self.assertTrue(self.match(mode="Approved",state="Approved"))
        self.assertTrue(self.match(mode="Awaiting review",state="Needs review"))
        self.assertFalse(self.match(mode="Awaiting review",state="Missing"))
        self.assertTrue(self.match(mode="Rejected / missing",state="Missing"))
        self.assertTrue(self.match(mode="Unassigned",unassigned=True))
        self.assertTrue(self.match(mode="Alternative takes",assignment_count=2))
        self.assertFalse(self.match(mode="Alternative takes",assignment_count=2,unassigned=True))

    def test_flagged_filter_retains_legacy_semantics(self):
        self.assertFalse(self.match(flagged=True))
        self.assertTrue(self.match(flagged=True,flags=("Warning",)))
        self.assertFalse(self.match(flagged=True,flags=("Warning",),state="Approved"))
        self.assertTrue(self.match(flagged=True,state="Missing"))

    def test_time_labels(self):
        self.assertEqual(time_label(3.2),"3.20")
        self.assertEqual(time_label(62.5),"1:02.50")
        self.assertEqual(time_label(3662.5),"1:01:02.50")


if __name__=="__main__":
    unittest.main()
