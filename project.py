"""Independent audio slots, script assignments, review history and project files."""
from __future__ import annotations

from dataclasses import dataclass, replace, asdict
import hashlib
import json
import math
import os
import shutil
from pathlib import Path
import tempfile

from speech2audacity import Region, read_script, weights, rms_frames
from alignment import Review
from audio_tools import cached_pcm

STATES=("Unreviewed","Approved","Needs review","Missing")


@dataclass(frozen=True)
class ExportPlan:
    regions: tuple[Region, ...]
    approved: int
    unreviewed: int
    needs_review: int
    missing: int
    approved_only: bool

    @property
    def summary(self):
        pending = self.unreviewed + self.needs_review
        disposition = "excluded" if self.approved_only else "included"
        return (f"{len(self.regions)} of {self.approved + pending + self.missing} lines to export.\n"
                f"{self.approved} approved. {pending} awaiting approval ({disposition}): "
                f"{self.unreviewed} unreviewed, {self.needs_review} marked Needs review.\n"
                f"{self.missing} marked missing (always excluded).")


@dataclass(frozen=True)
class Snapshot:
    slots: tuple[Review, ...]
    assignments: tuple[int, ...]
    states: tuple[str, ...]

    @classmethod
    def initial(cls, reviews):
        slots=tuple(reviews)
        return cls(slots,tuple(range(len(slots))),("Unreviewed",)*len(slots))

    def line(self, lines, index):
        return lines[self.assignments[index]]

    def swap(self,a,b):
        if a==b: return self
        if not (0<=a<len(self.slots) and 0<=b<len(self.slots)):
            raise ValueError("Invalid swap indices.")
        assignments=list(self.assignments)
        assignments[a],assignments[b]=assignments[b],assignments[a]
        slots=list(self.slots)
        states=list(self.states)
        for i in (a,b):
            slots[i]=Review(slots[i].region,("Assignment changed; listen to verify",))
            states[i]="Unreviewed"
        return Snapshot(tuple(slots),tuple(assignments),tuple(states))

    def with_review(self,index,review):
        slots=list(self.slots)
        states=list(self.states)
        slots[index]=review
        states[index]="Unreviewed"
        return replace(self,slots=tuple(slots),states=tuple(states))

    def mark(self,index,status):
        if status not in STATES: raise ValueError("Invalid review status.")
        states=list(self.states)
        states[index]=status
        return replace(self,states=tuple(states))

    def export_regions(self,lines,approved_only=False):
        return [replace(slot.region,name=self.line(lines,i).name)
                for i,slot in enumerate(self.slots)
                if self.states[i]!="Missing" and (not approved_only or self.states[i]=="Approved")]

    def plan_export(self, lines, approved_only=True):
        return ExportPlan(regions=tuple(self.export_regions(lines, approved_only)),
                          approved=self.states.count("Approved"),
                          unreviewed=self.states.count("Unreviewed"),
                          needs_review=self.states.count("Needs review"),
                          missing=self.states.count("Missing"),
                          approved_only=approved_only)

    def suggestions(self,lines):
        # Conservative adjacent swap heuristic; never changes assignments automatically.
        w=weights([self.line(lines,i) for i in range(len(self.slots))])
        result={}
        for i in range(len(w)-1):
            if any(s in ("Approved","Missing") for s in self.states[i:i+2]):
                continue
            a,b=(max(.02,r.region.end-r.region.start) for r in self.slots[i:i+2])
            actual=math.log(a/b)
            expected=math.log(w[i]/w[i+1])
            before=abs(actual-expected)
            after=abs(actual+expected)
            if actual*expected<0 and abs(actual)>.4 and abs(expected)>.4 and before-after>.8 and after<.8:
                if i not in result and i+1 not in result:
                    result[i]=i+1
                    result[i+1]=i
        return result


class History:
    def __init__(self,initial):
        self.current=initial
        self.undo_stack=[]
        self.redo_stack=[]

    def change(self,value):
        if value==self.current: return False
        self.undo_stack.append(self.current)
        self.undo_stack=self.undo_stack[-100:]
        self.current=value
        self.redo_stack.clear()
        return True

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.current)
            self.current=self.undo_stack.pop()
        return self.current

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.current)
            self.current=self.redo_stack.pop()
        return self.current


def fingerprint(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda:handle.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()


def encode(snapshot):
    return {"slots":[{"region":asdict(r.region),"flags":list(r.flags)} for r in snapshot.slots],
            "assignments":list(snapshot.assignments),"states":list(snapshot.states)}


def decode(obj,lines,duration):
    n=len(lines)
    assignments=obj["assignments"]
    states=obj["states"]
    slots=obj["slots"]
    if (len(slots)!=n or len(assignments)!=n or len(states)!=n or
        any(type(a) is not int for a in assignments) or sorted(assignments)!=list(range(n)) or
        any(s not in STATES for s in states)):
        raise ValueError("Invalid project assignments or review states.")
    reviews=[]
    previous=0.
    for slot in slots:
        r=Region(**slot["region"])
        if not (math.isfinite(r.start) and math.isfinite(r.end) and
                previous<=r.start<r.end<=duration+1e-8):
            raise ValueError("Invalid or overlapping project region.")
        flags=slot["flags"]
        if not isinstance(flags,list) or any(not isinstance(f,str) for f in flags):
            raise ValueError("Invalid project review flags.")
        reviews.append(Review(r,tuple(flags)))
        previous=r.end
    return Snapshot(tuple(reviews),tuple(assignments),tuple(states))


def valid_evidence(evidence,snapshot):
    """Transcripts are tied to the audio slot and its exact bounds, not its assignment."""
    result={}
    if not isinstance(evidence,dict): return result
    for key,value in evidence.items():
        try:
            i=int(key)
            if str(i)!=str(key) or not 0<=i<len(snapshot.slots): continue
            r=snapshot.slots[i].region
            if value["start"]==r.start and value["end"]==r.end and isinstance(value["text"],str):
                result[str(i)]={"start":r.start,"end":r.end,"text":value["text"]}
        except (ValueError,TypeError,KeyError): pass
    return result


def store_transcripts(evidence,snapshot,transcripts):
    result=valid_evidence(evidence,snapshot)
    for i,text in transcripts.items():
        if type(i) is not int or not 0<=i<len(snapshot.slots) or not isinstance(text,str):
            raise ValueError("Invalid recognition result.")
        r=snapshot.slots[i].region
        result[str(i)]={"start":r.start,"end":r.end,"text":text}
    return result


def relative_sources(path,data):
    result={}
    for key in ("script","audio"):
        if data.get(key):
            try: result[key]=os.path.relpath(Path(data[key]).resolve(),path.parent)
            except ValueError: pass  # Different Windows drive.
    return result


def project_inputs(path):
    obj=json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(obj,dict) or obj.get("version")!=1 or not isinstance(obj.get("inputs"),dict):
        raise ValueError("Invalid or unsupported project file.")
    return obj["inputs"]


def resolve_source(project_path,key,inputs,relative,hashes,overrides):
    original=inputs.get(key)
    if not original: return None
    if key in overrides:
        candidates=[Path(overrides[key])]
    else:
        candidates=[Path(original)]
        if relative.get(key): candidates.append(project_path.parent/relative[key])
    for candidate in candidates:
        try:
            if candidate.is_file() and fingerprint(candidate)==hashes[key]:
                return candidate.resolve()
        except OSError: pass
    raise ValueError(f"Source {key} missing or changed. Use File > Open with relocated sources and select the original unchanged file.")


def save_project(path,data,snapshot,output="",backup=False):
    """Save metadata atomically, never copying the source audio or HTML."""
    path=Path(path).resolve()
    for source in (data["script"],data["audio"]):
        if source and path==Path(source).resolve():
            raise ValueError("Project cannot replace an input file.")
    obj={"version":1,"inputs":data["inputs"],"hashes":data["hashes"],
         "duration":data["duration"],"summary":data["summary"],
         "names":[line.name for line in data["lines"]],
         "current":encode(snapshot),"original":encode(data["original"]),
         "output":output,"relative_sources":relative_sources(path,data),
         "recognition":valid_evidence(data.get("recognition",{}),snapshot)}
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as handle:
            tmp=Path(handle.name)
            json.dump(obj,handle,ensure_ascii=False,indent=2,allow_nan=False)
        if backup and path.is_file():
            backup_path=path.with_suffix(path.suffix+".bak")
            if any(source and backup_path.resolve()==Path(source).resolve()
                   for source in (data["script"],data["audio"])):
                raise ValueError("Backup cannot replace an input file.")
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as handle:
                backup_tmp=Path(handle.name)
            try:
                shutil.copyfile(path,backup_tmp)
                backup_tmp.replace(backup_path)
            finally:
                backup_tmp.unlink(missing_ok=True)
        tmp.replace(path)
    finally:
        if tmp is not None: tmp.unlink(missing_ok=True)


def load_project(path,overrides=None,previous=None):
    try:
        path=Path(path).resolve()
        obj=json.loads(path.read_text(encoding="utf-8"))
        if obj["version"]!=1: raise ValueError("Unsupported project version.")
        inputs=obj["inputs"]
        if not isinstance(inputs,dict) or any(not isinstance(v,str) for v in inputs.values()):
            raise ValueError("Invalid project inputs.")
        hashes=obj["hashes"]
        relative=obj.get("relative_sources",{})
        script=resolve_source(path,"script",inputs,relative,hashes,overrides or {})
        audio=resolve_source(path,"audio",inputs,relative,hashes,overrides or {})
        if script is None: raise ValueError("Project has no source script.")
        inputs={**inputs,"script":str(script),"audio":str(audio) if audio else ""}
        lines=read_script(script,inputs.get("character") or None)
        if [line.name for line in lines]!=obj["names"]:
            raise ValueError("Script filenames differ from saved project.")
        pcm,reused=cached_pcm(audio,hashes["audio"],previous) if audio else (None,False)
        levels,step,duration=(pcm.levels,pcm.step,pcm.duration) if pcm else ([],.02,float(obj["duration"]))
        if not math.isfinite(duration) or duration<=0 or abs(duration-float(obj["duration"]))>1e-6:
            raise ValueError("Recording duration differs from saved project.")
        current=decode(obj["current"],lines,duration)
        original=decode(obj["original"],lines,duration)
        return dict(script=script,audio=audio,lines=lines,duration=duration,levels=levels,
                    pcm=pcm,peaks=pcm.peaks if pcm else None,pcm_reused=reused,
                    step=step,summary=str(obj["summary"]),inputs=inputs,hashes=hashes,
                    original=original,history=History(current),saved_snapshot=current,
                    project_path=path,output=str(obj.get("output","")),
                    recognition=valid_evidence(obj.get("recognition",{}),current),
                    saved_recognition=valid_evidence(obj.get("recognition",{}),current))
    except (KeyError,TypeError,AttributeError,IndexError) as exc:
        raise ValueError("Invalid project file.") from exc
