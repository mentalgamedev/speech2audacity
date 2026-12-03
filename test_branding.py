"""Verify the new launcher and backward-compatible legacy CLI."""
from pathlib import Path
import subprocess
import sys
import unittest


class BrandingTests(unittest.TestCase):
    def test_both_entry_points(self):
        root=Path(__file__).resolve().parent
        for name in ("speech4games.py","speech2audacity.py"):
            with self.subTest(name=name):
                result=subprocess.run([sys.executable,str(root/name),"--help"],
                                      capture_output=True,text=True,check=True)
                self.assertIn("Speech4Games",result.stdout)
                self.assertIn("--audio",result.stdout)


if __name__=="__main__":
    unittest.main()
