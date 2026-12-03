import tempfile
import threading
import unittest
from pathlib import Path
import wave
from unittest.mock import patch

from alignment import Review
from speech2audacity import Line,Region
from project import Snapshot
from recognition import normalize,similarity,compare,transcribe_slots,LocalWhisper


class RecognitionTests(unittest.TestCase):
    def setUp(self):
        self.lines=[Line("1","A","The train will depart from platform seven","A1"),
                    Line("2","A","Right","A2"),
                    Line("3","B","Check the timetable","B3")]
        self.snap=Snapshot.initial(Review(Region(i,i+1,l.name),()) for i,l in enumerate(self.lines))

    def test_normalization(self):
        self.assertEqual(normalize("I’m RIGHT!"),"i'm right")
        self.assertEqual(similarity("Right!","right"),1.)
        self.assertEqual(similarity("Right",""),0.)

    def test_reciprocal_swap(self):
        transcripts={0:"Right.",1:"The train will depart from platform seven.",2:"Check the timetable"}
        results=compare(self.snap,self.lines,transcripts)
        self.assertEqual([r.partner for r in results],[1,0,None])
        fixed=self.snap.swap(0,1)
        self.assertTrue(all(r.status=="Text matches" for r in compare(fixed,self.lines,transcripts)))
        self.assertEqual(fixed.states,("Unreviewed",)*3)

    def test_no_one_sided_or_approved_swap(self):
        self.assertIsNone(compare(self.snap,self.lines,{0:"Right"})[0].partner)
        self.assertTrue(all(r.partner is None for r in compare(self.snap.mark(1,"Approved"),self.lines,
                        {0:"Right",1:self.lines[0].text})))

    def test_duplicate_text_ambiguous(self):
        lines=[*self.lines[:2],Line("3","B","Right","B3")]
        results=compare(self.snap,lines,{0:"Right",1:lines[0].text,2:"Right"})
        self.assertTrue(all(r.partner is None for r in results))

    def test_empty_transcript(self):
        self.assertEqual(compare(self.snap,self.lines,{0:"   "})[0].status,"No transcript")

    def test_local_model_path_validation(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError,"local faster-whisper"):
                LocalWhisper(folder)

    def test_backend_adapter_with_mock(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock
        backend=Mock()
        backend.transcribe.return_value=([SimpleNamespace(text=" Right.")],None)
        factory=Mock(return_value=backend)
        with tempfile.TemporaryDirectory() as folder:
            for name in ("model.bin","config.json","tokenizer.json"):
                (Path(folder)/name).touch()
            with patch.dict(sys.modules,{"faster_whisper":SimpleNamespace(WhisperModel=factory)}):
                local=LocalWhisper(folder)
                self.assertEqual(local.transcribe("clip.wav"),"Right.")
                self.assertTrue(factory.call_args.kwargs["local_files_only"])
                self.assertFalse(backend.transcribe.call_args.kwargs["condition_on_previous_text"])

    def test_fake_backend_and_cancel(self):
        class Fake:
            def transcribe(self,path,language):
                with wave.open(str(path),"rb") as w:
                    return str(w.readframes(1)[0])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"source.wav"
            with wave.open(str(path),"wb") as w:
                w.setparams((1,2,10,0,"NONE","not compressed"))
                w.writeframes(b"\x01\x00"*10+b"\x02\x00"*10+b"\x03\x00"*10)
            stop=threading.Event()
            output=transcribe_slots(path,self.snap,[0,1,2],Fake(),cancel=stop,
                                    progress=lambda i,n:stop.set() if n==2 else None)
            self.assertEqual(output,{0:"1",1:"2"})
            self.assertTrue(path.exists())


if __name__=="__main__":
    unittest.main()
