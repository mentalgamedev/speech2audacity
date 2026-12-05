"""Game-wide .s4g projects: embedded session metadata; external audio and scripts."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict,dataclass
import json
import math
import os
from pathlib import Path
import tempfile
import uuid

from speech2audacity import Line,read_script
from project import decode,session_document,load_session_document,UNASSIGNED
from production import Inventory
from ac_integration import scan_ac
from script_revisions import validate_revisions,revision_status
from delivery import validate_receipts,verify_receipts

FIELDS=("master","unity","speech","recordings","output","batches")
FORMAT="Speech4Games"


def reference(value,project_path):
    if not value:return {"absolute":"","relative":""}
    path=Path(value).expanduser().resolve()
    try: relative=os.path.relpath(path,Path(project_path).resolve().parent)
    except ValueError:relative=""
    return {"absolute":str(path),"relative":relative}


def resolve_reference(ref,project_path):
    if not ref["absolute"]:return ""
    absolute=Path(ref["absolute"])
    relative=Path(project_path).resolve().parent/ref["relative"] if ref["relative"] else None
    if relative is not None and relative.exists():return str(relative.resolve())
    return str(absolute)


def settings_values(doc,path):
    return {k:resolve_reference(doc["paths"][k],path) for k in FIELDS}


def new_game(name,path,settings=None):
    if not name.strip():raise ValueError("Enter a game project name.")
    return {"format":FORMAT,"version":1,"name":name.strip(),
            "paths":{k:reference((settings or {}).get(k,""),path) for k in FIELDS},
            "sessions":[],"language_targets":{},"script_revisions":{}}


def configure_game(doc,path,name,settings):
    if not name.strip():raise ValueError("Enter a game project name.")
    result=deepcopy(doc)
    result["name"]=name.strip()
    result["paths"]={k:reference(settings.get(k,""),path) for k in FIELDS}
    return result


def language_targets(doc,path):
    return {name:{k:resolve_reference(ref,path) for k,ref in target.items()}
            for name,target in doc.get("language_targets",{}).items()}


def set_language_target(doc,path,name,master,speech):
    name=name.strip()
    if not name or name.casefold()=="original" or not master.strip() or not speech.strip():
        raise ValueError("Enter a distinct language name, its own master HTML and speech folder.")
    result=deepcopy(doc)
    targets=result.setdefault("language_targets",{})
    if any(k.casefold()==name.casefold() and k!=name for k in targets):
        raise ValueError("A language with that name already exists.")
    targets[name]={"master":reference(master,path),"speech":reference(speech,path)}
    return result


def remove_language_target(doc,name):
    result=deepcopy(doc)
    if name not in result.get("language_targets",{}):raise ValueError("Unknown language target.")
    del result["language_targets"][name]
    result.get("script_revisions",{}).pop(name,None)
    return result


def line_key(line):
    return (line.id,line.character,line.text,line.name)


def manifest(entry):
    return tuple(Line(**row) for row in entry["lines"])


def validate_game(doc):
    try:
        if doc["format"]!=FORMAT or doc["version"]!=1 or not isinstance(doc["name"],str) or not doc["name"].strip():
            raise ValueError("Unsupported game project.")
        if set(doc["paths"])!=set(FIELDS):raise ValueError("Invalid game path settings.")
        for ref in doc["paths"].values():
            if set(ref)!={"absolute","relative"} or any(not isinstance(v,str) for v in ref.values()):
                raise ValueError("Invalid path reference.")
        targets=doc.get("language_targets",{})
        if not isinstance(targets,dict):raise ValueError("Invalid language targets.")
        seen={"original"}
        for label,target in targets.items():
            if not isinstance(label,str) or not label.strip() or label.casefold() in seen or set(target)!={"master","speech"}:
                raise ValueError("Invalid language target.")
            seen.add(label.casefold())
            for ref in target.values():
                if set(ref)!={"absolute","relative"} or any(not isinstance(v,str) for v in ref.values()) or not ref["absolute"]:
                    raise ValueError("Invalid language path reference.")
        validate_revisions(doc)
        validate_receipts(doc)
        ids=set()
        if not isinstance(doc["sessions"],list):raise ValueError("Invalid session list.")
        for entry in doc["sessions"]:
            key=entry["id"]
            if not isinstance(key,str) or not key or key in ids or not isinstance(entry["name"],str):
                raise ValueError("Invalid or duplicate session identifier.")
            ids.add(key)
            lines=manifest(entry)
            if not lines or any(not all(isinstance(v,str) for v in asdict(line).values()) for line in lines):
                raise ValueError("Invalid session script manifest.")
            names=[l.name for l in lines]
            obj=entry["session"]
            if names!=obj["names"] or len(set(n.casefold() for n in names))!=len(names):
                raise ValueError("Session manifest differs from its saved script.")
            duration=float(obj["duration"])
            if not math.isfinite(duration) or duration<=0 or obj["version"] not in (1,2):
                raise ValueError("Invalid session duration or version.")
            if not isinstance(obj["inputs"],dict) or any(not isinstance(v,str) for v in obj["inputs"].values()):
                raise ValueError("Invalid session inputs.")
            if any(not isinstance(obj["hashes"].get(k),str) for k in ("script",) if obj["inputs"].get(k)):
                raise ValueError("Invalid script fingerprint.")
            if obj["inputs"].get("audio") and not isinstance(obj["hashes"].get("audio"),str):
                raise ValueError("Invalid audio fingerprint.")
            decode(obj["current"],lines,duration,obj["version"])
            decode(obj["original"],lines,duration,obj["version"])
        return doc
    except (TypeError,KeyError,AttributeError,IndexError) as exc:
        raise ValueError("Invalid game project file.") from exc


def load_game(path):
    return validate_game(json.loads(Path(path).read_text(encoding="utf-8")))


def protected_sources(doc,path):
    settings=settings_values(doc,path)
    sources=[Path(settings["master"]).resolve()] if settings["master"] else []
    sources.extend(Path(t["master"]).resolve() for t in language_targets(doc,path).values())
    for entry in doc["sessions"]:
        obj=entry["session"]
        for key in ("script","audio"):
            original=obj["inputs"].get(key)
            if original:sources.append(Path(original).resolve())
            relative=obj.get("relative_sources",{}).get(key)
            if relative:sources.append((Path(path).parent/relative).resolve())
    return sources


def save_game(path,doc,create=False,expected=None):
    """Atomic replacement plus one previous-version backup; never replace source files."""
    path=Path(path).resolve()
    validate_game(doc)
    backup=path.with_suffix(path.suffix+".bak")
    if any(target==source or (target.exists() and source.exists() and target.samefile(source))
           for target in (path,backup) for source in protected_sources(doc,path)):
        raise ValueError("Game project or backup cannot replace an input source.")
    if create and path.exists():raise FileExistsError("Choose a new game project filename.")
    if path.exists():
        previous_bytes=path.read_bytes()
        previous=validate_game(json.loads(previous_bytes.decode("utf-8")))
        if expected is not None and previous!=expected:
            raise ValueError("Game changed on disk. Reopen it before saving; your active edits have not been discarded.")
    else:
        previous_bytes=None
        if expected is not None:raise ValueError("Saved game is missing. Reopen it before saving.")
    def stage(payload):
        temp=None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as handle:
                temp=Path(handle.name)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            return temp
        except Exception:
            if temp:temp.unlink(missing_ok=True)
            raise
    temp=stage(json.dumps(doc,ensure_ascii=False,indent=2,allow_nan=False).encode("utf-8"))
    backup_temp=None
    try:
        if previous_bytes is not None:
            if not path.is_file() or path.read_bytes()!=previous_bytes:
                raise ValueError("Game changed during save. Reopen before retrying.")
            backup_temp=stage(previous_bytes)
            backup_temp.replace(backup)
        elif path.exists():raise FileExistsError("A project appeared at this path during save.")
        if create:
            # Exclusive creation; no silent replacement if a file appeared.
            with path.open("xb") as out:
                try:out.write(temp.read_bytes())
                except Exception:
                    out.close()
                    path.unlink(missing_ok=True)
                    raise
        else:temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
        if backup_temp:backup_temp.unlink(missing_ok=True)


def get_session(doc,key):
    return next((e for e in doc["sessions"] if e["id"]==key),None)


def put_session(doc,path,data,snapshot,output,key=None,name=None):
    result=deepcopy(doc)
    prior=get_session(result,key) if key else None
    if key and prior is None:raise ValueError("Session no longer belongs to this project.")
    key=key or uuid.uuid4().hex
    entry={"id":key,"name":name or (prior["name"] if prior else Path(data["script"]).stem),
           "lines":[asdict(line) for line in data["lines"]],
           "session":session_document(path,data,snapshot,output)}
    if prior:result["sessions"][result["sessions"].index(prior)]=entry
    else:result["sessions"].append(entry)
    validate_game(result)
    return result,key


def rename_session(doc,key,name):
    if not name.strip():raise ValueError("Enter a session name.")
    result=deepcopy(doc)
    entry=get_session(result,key)
    if entry is None:raise ValueError("Unknown session.")
    entry["name"]=name.strip()
    return result


def remove_session(doc,key):
    result=deepcopy(doc)
    if get_session(result,key) is None:raise ValueError("Unknown session.")
    result["sessions"]=[e for e in result["sessions"] if e["id"]!=key]
    return result


def open_session(path,doc,key,previous=None,overrides=None):
    entry=get_session(doc,key)
    if entry is None:raise ValueError("Unknown recording session.")
    data=load_session_document(path,entry["session"],overrides,previous)
    if tuple(line_key(l) for l in data["lines"])!=tuple(line_key(l) for l in manifest(entry)):
        raise ValueError("Session script differs from the stored manifest.")
    data["game_session_id"]=key
    data["game_session_name"]=entry["name"]
    data["project_path"]=None
    return data


def session_has_source(entry,path):
    obj=entry["session"]
    audio=obj["inputs"].get("audio")
    if not audio:return False
    relative=obj.get("relative_sources",{}).get("audio")
    return Path(audio).is_file() or bool(relative and (Path(path).parent/relative).is_file())


@dataclass(frozen=True)
class Coverage:
    line: Line
    recorded: int
    approved: int
    outdated: int


@dataclass(frozen=True)
class Overview:
    rows: tuple[Coverage,...]
    inventory: Inventory|None
    basis: str
    conflicts: tuple[str,...]
    unavailable: tuple[str,...]
    revision_message: str=""
    pending: dict|None=None


def overview(doc,path,verify=False,language="Original"):
    """Use master script or saved session union; approvals are metadata, not content proof."""
    settings=settings_values(doc,path)
    if language!="Original":
        target=language_targets(doc,path).get(language)
        if target is None:raise ValueError("Unknown language target.")
        lines=read_script(Path(target["master"]))
        rows=tuple(Coverage(line,0,0,0) for line in lines)
        inventory=scan_ac(lines,target["speech"]) if verify else None
        message,pending=revision_status(doc,lines,language) if doc.get("script_revisions",{}).get(language) else ("No script baseline captured",{})
        return Overview(rows,inventory,f"{language} master sheet — file coverage only; session approvals not tracked",(),(),message,pending)
    by_name={}
    conflicts=set()
    if settings["master"]:
        lines=read_script(Path(settings["master"]))
        basis="Master script"
    else:
        for entry in doc["sessions"]:
            for line in manifest(entry):
                key=line.name.casefold()
                if key in by_name and line_key(by_name[key])!=line_key(line):conflicts.add(key)
                else:by_name[key]=line
        lines=list(by_name.values())
        basis="Saved session sheets only — not necessarily the complete game"
    expected={l.name.casefold():l for l in lines}
    recorded=defaultdict(int)
    approved=defaultdict(int)
    outdated=defaultdict(int)
    unavailable=[]
    for entry in doc["sessions"]:
        session=entry["session"]
        actual=manifest(entry)
        snap=decode(session["current"],actual,float(session["duration"]),session["version"])
        if not session_has_source(entry,path):
            unavailable.append(entry["name"])
            continue
        for a,status in zip(snap.assignments,snap.states):
            if a==UNASSIGNED or status=="Missing":continue
            line=actual[a]
            key=line.name.casefold()
            target=expected.get(key)
            if target is None or line_key(target)!=line_key(line) or key in conflicts:
                outdated[key]+=1
                continue
            recorded[key]+=1
            if status=="Approved":approved[key]+=1
    rows=tuple(Coverage(line,recorded[line.name.casefold()],approved[line.name.casefold()],outdated[line.name.casefold()])
               for line in lines)
    inventory=None
    if verify:
        if not settings["speech"]:raise ValueError("Set the optional Unity speech folder first.")
        if not lines:raise ValueError("Set a master script or save at least one recording session first.")
        inventory=verify_receipts(doc,scan_ac(lines,settings["speech"]))
    message,pending=revision_status(doc,lines) if settings["master"] and lines and doc.get("script_revisions",{}).get("Original") else ("No script baseline captured",{})
    return Overview(rows,inventory,basis,tuple(sorted(conflicts)),tuple(unavailable),message,pending)
