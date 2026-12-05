"""Conservative AC delivery and auditable export receipts.

Writes only explicitly qualified WAV targets inside the configured Speech folder.
Different existing assets are never replaced. A receipt records exact bytes
and the approved take at export time, not Unity import or dialogue correctness.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict,replace
import os
from pathlib import Path
import re
import shutil
import tempfile

from ac_integration import expected_resource,resources_prefix
from audio_tools import ExportOptions,export_processed
from production import AUDIO_EXTENSIONS,Inventory
from project import fingerprint,decode
from speech2audacity import Line,read_script
from script_revisions import index_lines,incompatible_exports


def line_identity(line):
    return (line.id,line.character,line.text,line.name)


def safe_component(part):
    return (bool(part) and part not in (".","..") and not part.endswith((".", " "))
            and not re.search(r'[<>:"/\\|?*\x00-\x1f]',part)
            and not re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",part,re.I))


def relative_target(root,line):
    expected=expected_resource(line)
    prefix=resources_prefix(root)
    if expected is None or prefix is None:
        raise ValueError(f"{line.name}: a Resources-qualified sheet path and folder are required.")
    parts=expected.split("/")
    parent=prefix.split("/") if prefix else []
    if parts[:len(parent)]!=parent or len(parts)<=len(parent):
        raise ValueError(f"{line.name}: expected resource is outside the configured Speech folder.")
    rest=parts[len(parent):]
    if not all(safe_component(p) for p in rest):
        raise ValueError(f"{line.name}: unsafe resource path.")
    return Path(*rest[:-1],rest[-1]+".wav")


def is_link(path):
    return path.is_symlink() or getattr(path,"is_junction",lambda:False)()


def checked_target(root,relative,create=False):
    """Reject symlinks, junctions, case collisions and competing audio extensions."""
    current=root
    for part in relative.parts[:-1]:
        if not current.exists():
            if not create:return root/relative
            raise ValueError("Unexpected missing parent.")
        matches=[p for p in current.iterdir() if p.name.casefold()==part.casefold()]
        if matches:
            if len(matches)!=1 or matches[0].name!=part or is_link(matches[0]) or not matches[0].is_dir():
                raise ValueError(f"Unsafe or case-mismatched directory: {current/part}")
            current=matches[0]
        elif create:
            current=current/part
            current.mkdir()
        else:return root/relative
    target=current/relative.name
    if current.exists():
        matches=[p for p in current.iterdir() if p.name.casefold()==target.name.casefold()
                 or (p.suffix.casefold() in AUDIO_EXTENSIONS and p.stem.casefold()==target.stem.casefold())]
        if matches and (len(matches)!=1 or matches[0].name!=target.name or
                        is_link(matches[0]) or not matches[0].is_file()):
            raise ValueError(f"Conflicting or unsafe audio target: {target}")
    return target


def approval_index(doc):
    """Index saved approvals once per scan, rather than decode sessions per line."""
    found=defaultdict(list)
    for entry in doc["sessions"]:
        lines=tuple(Line(**row) for row in entry["lines"])
        obj=entry["session"]
        snap=decode(obj["current"],lines,float(obj["duration"]),obj["version"])
        for i,(a,state) in enumerate(zip(snap.assignments,snap.states)):
            if a<0 or state!="Approved":continue
            candidate=lines[a]
            if obj["hashes"].get("audio"):
                found[line_identity(candidate)].append((candidate.resource_path,(entry["id"],i,snap.slots[i].region,obj["hashes"]["audio"])))
    return found


def approved_candidates(doc,line,index=None):
    """Return current approved candidates for this exact line across saved sessions."""
    indexed=approval_index(doc) if index is None else index
    return [candidate for resource,candidate in indexed.get(line_identity(line),())
            if not resource or not line.resource_path or resource==line.resource_path]


def select_preferred(doc,line,session_id,index):
    """Keep the chosen existing approval, demote competing approvals, never approve new audio."""
    candidates=approved_candidates(doc,line)
    if not any(k==session_id and i==index for k,i,_,_ in candidates):
        raise ValueError("Selected take is no longer approved.")
    updated=deepcopy(doc)
    for k,i,_,_ in candidates:
        if (k,i)!=(session_id,index):
            entry=next(e for e in updated["sessions"] if e["id"]==k)
            entry["session"]["current"]["states"][i]="Needs review"
    return updated


def validate_receipts(doc):
    records=doc.get("export_receipts",{})
    if not isinstance(records,dict):raise ValueError("Invalid export receipts.")
    for key,r in records.items():
        line=Line(**r["line"])
        if key!=line.id or not expected_resource(line):raise ValueError("Invalid receipt line.")
        for field in ("sha256","source_sha256"):
            if not isinstance(r[field],str) or not re.fullmatch("[0-9a-f]{64}",r[field]):
                raise ValueError("Invalid export fingerprint.")
        if not isinstance(r["session"],str) or type(r["index"]) is not int or r["index"]<0:
            raise ValueError("Invalid receipt source.")
        if not isinstance(r["start"],(int,float)) or not isinstance(r["end"],(int,float)) or not 0<=r["start"]<r["end"]:
            raise ValueError("Invalid receipt bounds.")
        if r["resource"]!=expected_resource(line):raise ValueError("Invalid receipt path.")


def deliver(doc,project_path,data,snapshot,root,master,options=ExportOptions()):
    """Stage complete approved clips, preflight all targets, then exclusively create files.

    Existing byte-identical WAVs are accepted, different files cause the entire
    preflight to fail. No Unity .meta file is touched. Newly written files are
    removed on failure when possible; newly created directories may remain.
    """
    if options.existing!="fail":raise ValueError("Direct delivery does not replace existing audio.")
    root=Path(root).resolve()
    from game_project import settings_values
    unity=settings_values(doc,project_path)["unity"]
    if unity and not root.is_relative_to((Path(unity)/"Assets").resolve()):
        raise ValueError("Speech folder must be inside the configured Unity Assets directory.")
    if not root.is_dir():raise ValueError("Choose an existing Unity Speech folder.")
    master=tuple(master)
    current=index_lines(master)
    source=Path(data["audio"]).resolve()
    if fingerprint(source)!=data["hashes"]["audio"] or fingerprint(data["script"])!=data["hashes"]["script"]:
        raise ValueError("Source files changed. Reanalyze first.")
    regions=tuple(snapshot.plan_export(data["lines"],True).regions)
    if not regions:raise ValueError("No approved takes to deliver.")
    if incompatible_exports(master,data["lines"],regions):
        raise ValueError("One or more approved lines do not match the current master sheet.")
    session=data.get("game_session_id")
    if not session:raise ValueError("Save the session inside the game project first.")
    by_name={l.name:l for l in data["lines"]}
    plan=[]
    target_keys=set()
    approvals=approval_index(doc)
    for r in regions:
        line=current[by_name[r.name].id]
        candidates=approved_candidates(doc,line,approvals)
        if len(candidates)!=1 or candidates[0][0]!=session:
            raise ValueError(f"{line.name}: resolve competing or unsaved approvals in the game manager first.")
        _,index,saved_region,source_hash=candidates[0]
        if (r.start,r.end)!=(saved_region.start,saved_region.end) or source_hash!=data["hashes"]["audio"]:
            raise ValueError(f"{line.name}: save the current approved take first.")
        relative=relative_target(root,line)
        key=relative.as_posix().casefold()
        if key in target_keys:raise ValueError("Duplicate output paths.")
        target_keys.add(key)
        target=checked_target(root,relative)
        if target.exists() and target.samefile(source):
            raise ValueError("Output cannot be the original recording.")
        plan.append((r,line,relative,index))
    updated=deepcopy(doc)
    receipts=updated.setdefault("export_receipts",{})
    written=[]
    identical=[]
    with tempfile.TemporaryDirectory(prefix="s4g-delivery-") as tmp:
        stage=Path(tmp)
        export_processed(source,stage,regions,options)
        staged=[]
        for r,line,relative,index in plan:
            clip=stage/(r.name+".wav")
            digest=fingerprint(clip)
            target=checked_target(root,relative)
            exists=target.exists()
            if exists and fingerprint(target)!=digest:
                raise FileExistsError(f"Different recording already exists: {target}. Back it up or move it explicitly first.")
            staged.append((clip,target,relative,digest,exists,r,line,index))
        if fingerprint(source)!=data["hashes"]["audio"] or fingerprint(data["script"])!=data["hashes"]["script"]:
            raise ValueError("Source files changed during export.")
        try:
            for clip,target,relative,digest,exists,r,line,index in staged:
                target=checked_target(root,relative,create=True)
                if exists:
                    if not target.is_file() or fingerprint(target)!=digest:
                        raise ValueError(f"Existing target changed: {target}")
                    identical.append(target)
                else:
                    with target.open("xb") as out:
                        written.append(target)
                        with clip.open("rb") as inp:shutil.copyfileobj(inp,out)
                    if fingerprint(target)!=digest:raise ValueError(f"Output failed checksum: {target}")
                receipts[line.id]={"line":asdict(line),"resource":expected_resource(line),
                    "sha256":digest,"source_sha256":data["hashes"]["audio"],
                    "session":session,"index":index,"start":r.start,"end":r.end}
        except Exception:
            for target in written:
                try:target.unlink()
                except OSError:pass
            raise
    return updated,tuple(written),tuple(identical)


def verify_receipts(doc,inventory):
    """Add independent receipt status without changing inventory's path categories."""
    entries=[]
    receipts=doc.get("export_receipts",{})
    approvals=approval_index(doc) if receipts else {}
    for entry in inventory.entries:
        receipt=receipts.get(entry.line.id)
        result="No export receipt"
        if receipt:
            if receipt["line"]!=asdict(entry.line) or receipt["resource"]!=expected_resource(entry.line):
                result="Outdated receipt"
            elif entry.status!="Present" or len(entry.files)!=1:
                result="Path or audio needs attention"
            else:
                try:
                    if fingerprint(entry.files[0])!=receipt["sha256"]:result="Checksum differs"
                    else:
                        candidates=approved_candidates(doc,entry.line,approvals)
                        if len(candidates)==1:
                            k,i,r,h=candidates[0]
                            if (k,i,r.start,r.end,h)==(receipt["session"],receipt["index"],receipt["start"],receipt["end"],receipt["source_sha256"]):
                                result="Verified export"
                            else:result="Matches prior export; approval changed"
                        else:result="Matches prior export; approval unresolved"
                except OSError:result="Cannot read checksum"
        entries.append(replace(entry,verification=result))
    return replace(inventory,entries=tuple(entries))
