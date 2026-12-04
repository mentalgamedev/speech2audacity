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

from speech2audacity import Line, Region, read_script, weights, rms_frames, detect_gaps
from alignment import Review
from audio_tools import cached_pcm

STATES=("Unreviewed","Approved","Needs review","Missing")
UNASSIGNED=-1
UNASSIGNED_LINE=Line("","","Unassigned audio — choose a script line or leave excluded","(Unassigned)")


@dataclass(frozen=True)
class ExportPlan:
    regions: tuple[Region, ...]
    approved: int
    unreviewed: int
    needs_review: int
    missing: int
    approved_only: bool
    ambiguous: int=0
    unassigned: int=0
    alternatives: int=0

    @property
    def summary(self):
        pending = self.unreviewed + self.needs_review
        disposition = "excluded" if self.approved_only else "included"
        return (f"{len(self.regions)} of {self.approved + pending + self.missing} lines to export.\n"
                f"{self.approved} approved. {pending} awaiting approval ({disposition}): "
                f"{self.unreviewed} unreviewed, {self.needs_review} marked Needs review.\n"
                f"{self.missing} missing (always excluded)."
                f"\n{self.ambiguous} lines have unresolved alternative takes (excluded); "
                f"{self.unassigned} unassigned audio regions; {self.alternatives} additional assigned takes.")


@dataclass(frozen=True)
class Snapshot:
    slots: tuple[Review, ...]
    assignments: tuple[int, ...]
    states: tuple[str, ...]

    @classmethod
    def initial(cls, reviews, unassigned=False):
        slots=tuple(reviews)
        assignments=(UNASSIGNED,)*len(slots) if unassigned else tuple(range(len(slots)))
        return cls(slots,assignments,("Unreviewed",)*len(slots))

    def line(self, lines, index):
        assignment=self.assignments[index]
        return UNASSIGNED_LINE if assignment==UNASSIGNED else lines[assignment]

    def assign(self,index,assignment,line_count):
        if not 0<=index<len(self.slots) or type(assignment) is not int or not UNASSIGNED<=assignment<line_count:
            raise ValueError("Invalid script assignment.")
        if self.assignments[index]==assignment: return self
        assignments=list(self.assignments)
        assignments[index]=assignment
        slots=list(self.slots)
        states=list(self.states)
        slots[index]=Review(slots[index].region,("Assignment changed; listen to verify",))
        states[index]="Unreviewed"
        return Snapshot(tuple(slots),tuple(assignments),tuple(states))

    def split(self,index,time):
        if not 0<=index<len(self.slots): raise ValueError("Invalid region.")
        r=self.slots[index].region
        if not math.isfinite(time) or not r.start<time<r.end:
            raise ValueError("Split point must be inside the region.")
        left=Review(replace(r,end=time),("Split region; listen to verify",))
        right=Review(Region(time,r.end,"Unassigned"),("Split region; assign dialogue",))
        return Snapshot(self.slots[:index]+(left,right)+self.slots[index+1:],
                        self.assignments[:index]+(self.assignments[index],UNASSIGNED)+self.assignments[index+1:],
                        self.states[:index]+("Unreviewed","Unreviewed")+self.states[index+1:])

    def merge_next(self,index):
        if not 0<=index<len(self.slots)-1: raise ValueError("Select a region with a following region.")
        a,b=self.slots[index:index+2]
        x,y=self.assignments[index:index+2]
        assignment=x if x==y or y==UNASSIGNED else y if x==UNASSIGNED else UNASSIGNED
        merged=Review(Region(a.region.start,b.region.end,a.region.name),("Merged region; listen to verify",))
        return Snapshot(self.slots[:index]+(merged,)+self.slots[index+2:],
                        self.assignments[:index]+(assignment,)+self.assignments[index+2:],
                        self.states[:index]+("Unreviewed",)+self.states[index+2:])

    def remove(self,index):
        if not 0<=index<len(self.slots): raise ValueError("Invalid region.")
        return Snapshot(self.slots[:index]+self.slots[index+1:],
                        self.assignments[:index]+self.assignments[index+1:],
                        self.states[:index]+self.states[index+1:])

    def insert(self,start,end,duration):
        if not all(math.isfinite(x) for x in (start,end,duration)) or not 0<=start<end<=duration:
            raise ValueError("Region must be within the recording and have positive length.")
        i=next((i for i,s in enumerate(self.slots) if s.region.start>=start),len(self.slots))
        if (i and self.slots[i-1].region.end>start) or (i<len(self.slots) and end>self.slots[i].region.start):
            raise ValueError("New region overlaps existing audio.")
        slot=Review(Region(start,end,"Unassigned"),("New region; assign dialogue",))
        return Snapshot(self.slots[:i]+(slot,)+self.slots[i:],
                        self.assignments[:i]+(UNASSIGNED,)+self.assignments[i:],
                        self.states[:i]+("Unreviewed",)+self.states[i:]),i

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
        if not 0<=index<len(self.slots): raise ValueError("Invalid region.")
        assignment=self.assignments[index]
        if status=="Approved" and assignment==UNASSIGNED:
            raise ValueError("Assign the audio to a script line before approving.")
        states=list(self.states)
        if status=="Approved":
            for i,a in enumerate(self.assignments):
                if i!=index and a==assignment and states[i]=="Approved":
                    states[i]="Needs review"
        states[index]=status
        return replace(self,states=tuple(states))

    def groups(self,line_count):
        """Active candidate slots for each script line, excluding rejected takes."""
        groups=[[] for _ in range(line_count)]
        for i,a in enumerate(self.assignments):
            if a!=UNASSIGNED and self.states[i]!="Missing":
                groups[a].append(i)
        return groups

    def export_regions(self,lines,approved_only=False):
        return list(self.plan_export(lines,approved_only).regions)

    def plan_export(self, lines, approved_only=True):
        counts=dict(approved=0,unreviewed=0,needs_review=0,missing=0)
        chosen=[]
        ambiguous=0
        alternatives=0
        for a,indices in enumerate(self.groups(len(lines))):
            if not indices:
                counts["missing"]+=1
                continue
            alternatives+=max(0,len(indices)-1)
            approved=[i for i in indices if self.states[i]=="Approved"]
            if len(approved)==1:
                counts["approved"]+=1
                chosen.append(approved[0])
            elif len(indices)==1 and not approved:
                i=indices[0]
                counts["needs_review" if self.states[i]=="Needs review" else "unreviewed"]+=1
                if not approved_only: chosen.append(i)
            else:
                counts["needs_review"]+=1
                ambiguous+=1
        regions=tuple(replace(self.slots[i].region,name=self.line(lines,i).name) for i in sorted(chosen))
        return ExportPlan(regions=regions,**counts,approved_only=approved_only,
                          ambiguous=ambiguous,unassigned=self.assignments.count(UNASSIGNED),
                          alternatives=alternatives)

    def suggestions(self,lines):
        # Conservative adjacent swap heuristic; never changes assignments automatically.
        w=weights([self.line(lines,i) for i in range(len(self.slots))])
        result={}
        for i in range(len(w)-1):
            a_id,b_id=self.assignments[i:i+2]
            if UNASSIGNED in (a_id,b_id) or a_id==b_id or self.assignments.count(a_id)>1 or self.assignments.count(b_id)>1:
                continue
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


def free_takes(levels,step,duration,threshold=-40.,min_gap=.18,leading=.1,trailing=.15):
    """Detect chronological audio regions without inventing script assignments."""
    if not all(math.isfinite(x) for x in (step,duration,threshold,min_gap,leading,trailing)):
        raise ValueError("Audio settings must be finite.")
    if step<=0 or duration<=0 or threshold>=0 or min_gap<=0 or min(leading,trailing)<0:
        raise ValueError("Invalid audio settings.")
    first,last,gaps=detect_gaps(levels,step,threshold,min_gap)
    nodes=[(first,first),*gaps,(min(last,duration),min(last,duration))]
    reviews=[]
    for i,((a,b),(c,d)) in enumerate(zip(nodes,nodes[1:])):
        start=max(0. if i==0 else (a+b)/2,b-leading)
        end=min(duration if i==len(nodes)-2 else (c+d)/2,c+trailing)
        if start<end:
            reviews.append(Review(Region(start,end,"Unassigned"),("Detected audio; assign dialogue",)))
    if not reviews: raise ValueError("No audio regions detected.")
    return Snapshot.initial(reviews,unassigned=True)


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


def decode(obj,lines,duration,version=1):
    n=len(lines)
    assignments=obj["assignments"]
    states=obj["states"]
    slots=obj["slots"]
    if (len(slots)!=len(assignments) or len(slots)!=len(states) or
        any(type(a) is not int or not UNASSIGNED<=a<n for a in assignments) or
        any(s not in STATES for s in states)):
        raise ValueError("Invalid project assignments or review states.")
    if version==1 and (len(slots)!=n or sorted(assignments)!=list(range(n))):
        raise ValueError("Invalid legacy project assignments.")
    approvals=[a for a,s in zip(assignments,states) if s=="Approved"]
    if UNASSIGNED in approvals or len(approvals)!=len(set(approvals)):
        raise ValueError("A script line may have at most one approved take.")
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
    by_bounds={}
    for value in evidence.values():
        try:
            if isinstance(value["text"],str):
                by_bounds[value["start"],value["end"]]=value["text"]
        except (ValueError,TypeError,KeyError): pass
    for i,slot in enumerate(snapshot.slots):
        r=slot.region
        key=(r.start,r.end)
        if key in by_bounds:
            result[str(i)]={"start":r.start,"end":r.end,"text":by_bounds[key]}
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
    if not isinstance(obj,dict) or obj.get("version") not in (1,2) or not isinstance(obj.get("inputs"),dict):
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


def session_document(path,data,snapshot,output=""):
    """Build portable session metadata for a standalone or game-level project."""
    path=Path(path).resolve()
    return {"version":2,"inputs":data["inputs"],"hashes":data["hashes"],
         "duration":data["duration"],"summary":data["summary"],
         "names":[line.name for line in data["lines"]],
         "current":encode(snapshot),"original":encode(data["original"]),
         "output":output,"relative_sources":relative_sources(path,data),
         "recognition":valid_evidence(data.get("recognition",{}),snapshot)}


def save_project(path,data,snapshot,output="",backup=False):
    """Save metadata atomically, never copying the source audio or HTML."""
    path=Path(path).resolve()
    for source in (data["script"],data["audio"]):
        if source and path==Path(source).resolve():
            raise ValueError("Project cannot replace an input file.")
    obj=session_document(path,data,snapshot,output)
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
    path=Path(path).resolve()
    return load_session_document(path,json.loads(path.read_text(encoding="utf-8")),overrides,previous)


def load_session_document(path,obj,overrides=None,previous=None):
    try:
        path=Path(path).resolve()
        version=obj["version"]
        if version not in (1,2): raise ValueError("Unsupported project version.")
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
        current=decode(obj["current"],lines,duration,version)
        original=decode(obj["original"],lines,duration,version)
        return dict(script=script,audio=audio,lines=lines,duration=duration,levels=levels,
                    pcm=pcm,peaks=pcm.peaks if pcm else None,pcm_reused=reused,
                    step=step,summary=str(obj["summary"]),inputs=inputs,hashes=hashes,
                    original=original,history=History(current),saved_snapshot=current,
                    project_path=path,output=str(obj.get("output","")),
                    recognition=valid_evidence(obj.get("recognition",{}),current),
                    saved_recognition=valid_evidence(obj.get("recognition",{}),current))
    except (KeyError,TypeError,AttributeError,IndexError) as exc:
        raise ValueError("Invalid project file.") from exc
