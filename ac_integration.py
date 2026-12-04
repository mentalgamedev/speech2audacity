"""Read-only Adventure Creator Resources-path inventory.

Path comparison is scoped to the chosen folder, not the Unity AssetDatabase.
Never infer translated paths, resolve Addressables, or change assets.
"""
from __future__ import annotations

from collections import defaultdict
import os
from pathlib import Path
import re

from production import AUDIO_EXTENSIONS,Entry,Inventory,audio_detail


def expected_resource(line):
    """Return a safe extensionless Resources-relative key, or None.

    Only explicitly Resources-qualified sheet paths are authoritative.
    Other paths remain displayable evidence, not filesystem instructions.
    """
    raw=line.resource_path.replace("\\","/")
    if not raw:return None
    parts=raw.split("/")
    if any(not p or p in (".","..") or re.search(r'[<>:"|?*\x00-\x1f]',p) for p in parts):
        return None
    anchors=[i for i,p in enumerate(parts) if p.casefold()=="resources"]
    if len(anchors)!=1:return None
    rest=parts[anchors[0]+1:]
    if not rest or rest[-1]!=line.name:return None
    return "/".join(rest)


def resources_prefix(root):
    parts=root.parts
    indices=[i for i,p in enumerate(parts) if p.casefold()=="resources"]
    return "/".join(parts[indices[-1]+1:]) if indices else None


def index_audio(root):
    """Fail on directory read errors instead of claiming files are missing."""
    paths=[]
    def on_error(exc):raise exc
    for folder,dirs,files in os.walk(root,onerror=on_error,followlinks=False):
        base=Path(folder)
        dirs[:]=[d for d in dirs if not (base/d).is_symlink() and
                 not getattr(base/d,"is_junction",lambda:False)()]
        for name in files:
            p=base/name
            if p.suffix.casefold() in AUDIO_EXTENSIONS and not p.is_symlink() and p.is_file():
                paths.append(p)
    return sorted(paths,key=lambda p:(str(p).casefold(),str(p)))


def scan_ac(lines,directory):
    """Exact Resources-relative paths where available; conservative filename fallback."""
    lines=tuple(lines)
    if not lines:raise ValueError("A nonempty master script is required.")
    names=[l.name.casefold() for l in lines]
    if len(names)!=len(set(names)):raise ValueError("Duplicate script filenames.")
    root=Path(directory).resolve()
    if not root.is_dir():raise ValueError("Choose an existing speech directory.")
    prefix=resources_prefix(root)
    all_files=index_audio(root)
    by_name=defaultdict(list)
    by_key=defaultdict(list)
    resource_keys={}
    for path in all_files:
        by_name[path.stem.casefold()].append(path)
        # Actual resource path is measured from the nearest Resources ancestor,
        # including a nested Resources folder if one exists.
        parent_prefix=resources_prefix(path.parent)
        if parent_prefix is not None:
            key="/".join(filter(None,(parent_prefix,path.stem)))
            resource_keys[path]=key
            by_key[key.casefold()].append(path)
    entries=[]
    used=set()
    for line in lines:
        expected=expected_resource(line)
        namesakes=tuple(by_name.get(line.name.casefold(),()))
        exact=tuple(by_key.get(expected.casefold(),())) if expected is not None else ()
        display=("Resources/"+expected) if expected is not None else line.resource_path
        if expected is not None and exact:
            used.update(exact)
            if len(exact)>1:
                entries.append(Entry(line,"Duplicate","Multiple assets at the expected Resources path",exact,display))
                continue
            path=exact[0]
            ok,detail=audio_detail(path)
            if resource_keys[path]!=expected:
                ok=False
                detail="Resource path case differs; "+detail
            if len(namesakes)>1:
                detail+=f"; {len(namesakes)-1} other same-name file(s) elsewhere (not this resource)"
            entries.append(Entry(line,"Present" if ok else "Check","Expected Resources path: "+detail,exact,display))
            continue
        if not namesakes:
            detail="No matching audio filename within selected folder"
            if expected:detail+="; expected "+display
            entries.append(Entry(line,"Missing",detail,(),display))
            continue
        used.update(namesakes)
        if expected or line.resource_path:
            # Even multiple wrong-path matches are not duplicates of a verified resource.
            reason=("Expected Resources path not found" if expected else "Sheet path is not a recognized Resources path")
            if prefix is None:reason+="; selected folder is outside Resources"
            entries.append(Entry(line,"Check",reason+"; found filename candidate(s) only",namesakes,display))
        elif len(namesakes)>1:
            entries.append(Entry(line,"Duplicate","Multiple filename candidates; sheet has no resource path",namesakes))
        else:
            path=namesakes[0]
            ok,detail=audio_detail(path)
            if path.stem!=line.name:
                ok=False
                detail="Filename case differs; "+detail
            if path.parent!=root:
                ok=False
                detail="Nested path; sheet has no resource path; "+detail
            else:
                detail="Filename-only match (no sheet resource path); "+detail
            entries.append(Entry(line,"Present" if ok else "Check",detail,namesakes))
    return Inventory(tuple(entries),tuple(p for p in all_files if p not in used),root)
