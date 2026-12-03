"""Independent audio slots, script assignments, review history and project files."""
from __future__ import annotations

from dataclasses import dataclass, replace, asdict
import hashlib
import json
import math
from pathlib import Path
import tempfile

from speech2audacity import Region, read_script, weights, rms_frames
from alignment import Review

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


def save_project(path,data,snapshot,output=""):
    """Save metadata atomically, never copying the source audio or HTML."""
    path=Path(path).resolve()
    for source in (data["script"],data["audio"]):
        if source and path==Path(source).resolve():
            raise ValueError("Project cannot replace an input file.")
    obj={"version":1,"inputs":data["inputs"],"hashes":data["hashes"],
         "duration":data["duration"],"summary":data["summary"],
         "names":[line.name for line in data["lines"]],
         "current":encode(snapshot),"original":encode(data["original"]),
         "output":output}
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as handle:
            tmp=Path(handle.name)
            json.dump(obj,handle,ensure_ascii=False,indent=2,allow_nan=False)
        tmp.replace(path)
    finally:
        if tmp is not None: tmp.unlink(missing_ok=True)


def load_project(path):
    try:
        obj=json.loads(Path(path).read_text(encoding="utf-8"))
        if obj["version"]!=1: raise ValueError("Unsupported project version.")
        inputs=obj["inputs"]
        if not isinstance(inputs,dict) or any(not isinstance(v,str) for v in inputs.values()):
            raise ValueError("Invalid project inputs.")
        script=Path(inputs["script"])
        audio=Path(inputs["audio"]) if inputs.get("audio") else None
        hashes={"script":fingerprint(script),"audio":fingerprint(audio) if audio else None}
        if hashes!=obj["hashes"]:
            raise ValueError("Source HTML or WAV changed since the project was created. Reanalyze the source files.")
        lines=read_script(script,inputs.get("character") or None)
        if [line.name for line in lines]!=obj["names"]:
            raise ValueError("Script filenames differ from saved project.")
        levels,step,duration=rms_frames(audio) if audio else ([],.02,float(obj["duration"]))
        if not math.isfinite(duration) or duration<=0 or abs(duration-float(obj["duration"]))>1e-6:
            raise ValueError("Recording duration differs from saved project.")
        current=decode(obj["current"],lines,duration)
        original=decode(obj["original"],lines,duration)
        return dict(script=script,audio=audio,lines=lines,duration=duration,levels=levels,
                    step=step,summary=str(obj["summary"]),inputs=inputs,hashes=hashes,
                    original=original,history=History(current),saved_snapshot=current,
                    project_path=Path(path).resolve(),output=str(obj.get("output","")))
    except (KeyError,TypeError,AttributeError,IndexError) as exc:
        raise ValueError("Invalid project file.") from exc
