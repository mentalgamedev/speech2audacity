"""Optional offline speech recognition and conservative assignment suggestions.

The core comparison functions need only the standard library. The backend is
loaded lazily, uses an explicitly supplied local CTranslate2 model directory,
and never receives script text as a prompt.
"""
from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
import re
import tempfile
import unicodedata

from audio_export import preview_wav
from project import UNASSIGNED


def normalize(text):
    text=unicodedata.normalize("NFKC",text).casefold().replace("’","'")
    return " ".join(re.findall(r"[^\W_]+(?:'[^\W_]+)*",text,re.UNICODE))


def similarity(expected,recognized):
    a,b=normalize(expected),normalize(recognized)
    if not a or not b: return 0.
    if a==b: return 1.
    # Combine word sequence and character similarity; this is NOT ASR confidence.
    return .65*SequenceMatcher(None,a.split(),b.split(),autojunk=False).ratio()+.35*SequenceMatcher(None,a,b,autojunk=False).ratio()


@dataclass(frozen=True)
class Finding:
    index: int
    expected: str
    transcript: str
    score: float
    status: str
    partner: int|None=None


def compare(snapshot,lines,transcripts,window=8):
    """Compare slot-indexed transcripts. Propose only unambiguous reciprocal swaps.

    No automatic approval, no global reassignment, no guessing for missing
    transcripts or duplicate normalized script text. Approved/missing slots
    are never swap candidates.
    """
    expected=[snapshot.line(lines,i).text if a!=UNASSIGNED else "" for i,a in enumerate(snapshot.assignments)]
    n=len(expected)
    scores={}
    for i,text in transcripts.items():
        if type(i) is not int or not 0<=i<n: raise ValueError("Invalid transcript index.")
        if not isinstance(text,str): raise ValueError("Transcript must be text.")
        scores[i]=similarity(expected[i],text)
    eligible={i for i in scores if snapshot.assignments[i]!=UNASSIGNED
              and snapshot.assignments.count(snapshot.assignments[i])==1
              and snapshot.states[i] not in ("Approved","Missing")
              and normalize(transcripts[i]) and scores[i]<.75}
    best={}
    for i in sorted(eligible):
        candidates=[]
        for j in range(max(0,i-window),min(n,i+window+1)):
            if j==i: continue
            # Include even unavailable/approved candidates as ambiguity competitors.
            value=similarity(expected[j],transcripts[i])
            candidates.append((value,j))
        candidates.sort(reverse=True)
        if candidates:
            value,j=candidates[0]
            runner=candidates[1][0] if len(candidates)>1 else 0.
            if (j in eligible and value>=.85 and value-scores[i]>=.30
                and value-runner>=.12):
                best[i]=j
    partners={i:j for i,j in best.items() if best.get(j)==i}
    return tuple(Finding(i,expected[i],transcripts[i],scores[i],
                         "Possible swap" if i in partners else
                         "No transcript" if not normalize(transcripts[i]) else
                         "Unassigned audio" if snapshot.assignments[i]==UNASSIGNED else
                         "Text matches" if scores[i]>=.85 else "Check wording",
                         partners.get(i))
                 for i in sorted(transcripts))


class LocalWhisper:
    def __init__(self,model_directory,device="cpu"):
        path=Path(model_directory).expanduser().resolve()
        required=("model.bin","config.json","tokenizer.json")
        if not path.is_dir() or any(not (path/name).is_file() for name in required):
            raise ValueError("Choose a local faster-whisper model folder containing model.bin, config.json and tokenizer.json.")
        if device not in ("cpu","cuda"): raise ValueError("Unsupported device.")
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise RuntimeError("Optional dependency unavailable. Run py -m pip install faster-whisper, then restart the source application.") from exc
        self.model=WhisperModel(str(path),device=device,
                               compute_type="int8" if device=="cpu" else "float16",
                               local_files_only=True)

    def transcribe(self,path,language="en"):
        segments,_=self.model.transcribe(str(path),language=language or None,
                                        task="transcribe",beam_size=5,
                                        condition_on_previous_text=False,
                                        vad_filter=False)
        return " ".join(s.text.strip() for s in segments).strip()


def transcribe_slots(audio,snapshot,indices,backend,language="en",cancel=None,progress=None):
    """Read only the requested chronological slots, using temporary 16-bit clips."""
    output={}
    with tempfile.TemporaryDirectory(prefix="s2a-asr-") as directory:
        path=Path(directory)/"clip.wav"
        for i in indices:
            if cancel is not None and cancel.is_set(): break
            if type(i) is not int or not 0<=i<len(snapshot.slots): raise ValueError("Invalid slot.")
            preview_wav(audio,path,snapshot.slots[i].region)
            output[i]=backend.transcribe(path,language)
            if progress is not None: progress(i,len(output))
    return output
