"""Persistent, conservative dialogue revision tracking by unique AC speech ID."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict,dataclass
from speech2audacity import Line
from production import Entry


@dataclass(frozen=True)
class Change:
    id: str
    before: Line|None
    after: Line|None
    reasons: tuple[str,...]


REASONS=("Added","Removed","Dialogue changed","Speaker changed","Filename changed","Resource path changed")


def index_lines(lines):
    result={}
    names=set()
    for line in lines:
        if not isinstance(line,Line) or any(not isinstance(v,str) for v in asdict(line).values()):
            raise ValueError("Invalid script line.")
        if not line.id or line.id in result:
            raise ValueError(f"Duplicate or empty speech ID: {line.id!r}. A unique AC speech ID is required for revision tracking.")
        if not line.name or line.name.casefold() in names:
            raise ValueError("Duplicate or empty expected audio filename.")
        names.add(line.name.casefold())
        result[line.id]=line
    if not result:raise ValueError("A nonempty complete master script is required.")
    return result


def compare_scripts(before,after):
    """Stable IDs, exact parsed text; changing order alone is not a revision."""
    old=index_lines(before)
    new=index_lines(after)
    changes=[]
    for key,line in new.items():
        prior=old.get(key)
        if prior is None:
            reasons=("Added",)
        else:
            reasons=tuple(reason for field,reason in (
                ("text","Dialogue changed"),("character","Speaker changed"),
                ("name","Filename changed"),("resource_path","Resource path changed")
            ) if getattr(prior,field)!=getattr(line,field))
        if reasons:changes.append(Change(key,prior,line,reasons))
    for key,line in old.items():
        if key not in new:changes.append(Change(key,line,None,("Removed",)))
    return tuple(changes)


def saved_revision(doc,language="Original"):
    return doc.get("script_revisions",{}).get(language)


def baseline_lines(revision):
    return tuple(Line(**row) for row in revision["lines"])


def validate_revisions(doc):
    records=doc.get("script_revisions",{})
    if not isinstance(records,dict):raise ValueError("Invalid script revisions.")
    allowed={"Original",*doc.get("language_targets",{})}
    for target,r in records.items():
        if target not in allowed or not isinstance(r,dict):
            raise ValueError("Invalid revision target.")
        if type(r.get("number")) is not int or r["number"]<1:
            raise ValueError("Invalid revision number.")
        if not isinstance(r.get("lines"),list):raise ValueError("Invalid baseline.")
        lines=index_lines(baseline_lines(r))
        pending=r["pending"]
        if not isinstance(pending,dict):raise ValueError("Invalid pending changes.")
        for key,reasons in pending.items():
            if key not in lines or not isinstance(reasons,list) or not reasons or any(x not in REASONS or x=="Removed" for x in reasons):
                raise ValueError("Invalid pending script change.")
        if not isinstance(r["last_changes"],list):raise ValueError("Invalid change list.")
        for change in r["last_changes"]:
            if not isinstance(change["id"],str) or not isinstance(change["reasons"],list) or not change["reasons"]:
                raise ValueError("Invalid change record.")
            if any(reason not in REASONS for reason in change["reasons"]):
                raise ValueError("Invalid change reason.")
            for key in ("before","after"):
                if change[key] is not None:
                    line=Line(**change[key])
                    if line.id!=change["id"] or any(not isinstance(v,str) for v in asdict(line).values()):
                        raise ValueError("Invalid changed line.")


def capture_revision(doc,lines,language="Original"):
    """Initial capture is a reference snapshot, not an assertion of audio validity."""
    if saved_revision(doc,language):raise ValueError("A baseline already exists; compare and import instead.")
    lines=tuple(lines)
    index_lines(lines)
    result=deepcopy(doc)
    result.setdefault("script_revisions",{})[language]={
        "number":1,"lines":[asdict(l) for l in lines],"pending":{},"last_changes":[]}
    validate_revisions(result)
    return result


def import_revision(doc,lines,language="Original"):
    lines=tuple(lines)
    previous=saved_revision(doc,language)
    if previous is None:return capture_revision(doc,lines,language)
    changes=compare_scripts(baseline_lines(previous),lines)
    result=deepcopy(doc)
    current=result["script_revisions"][language]
    current["lines"]=[asdict(l) for l in lines]
    if changes:
        current["number"]+=1
        current["last_changes"]=[{**asdict(c),"reasons":list(c.reasons)} for c in changes]
        # Never silently clear work just because a newer sheet was imported.
        for change in changes:
            if change.after is None:
                current["pending"].pop(change.id,None)
            else:
                reasons=current["pending"].get(change.id,[])
                current["pending"][change.id]=list(dict.fromkeys([*reasons,*change.reasons]))
    validate_revisions(result)
    return result


def acknowledge(doc,ids,language="Original"):
    result=deepcopy(doc)
    r=saved_revision(result,language)
    if not r:raise ValueError("Capture a baseline first.")
    for key in ids:r["pending"].pop(key,None)
    return result


def revision_status(doc,lines,language="Original"):
    r=saved_revision(doc,language)
    if not r:return "No script baseline captured",{}
    changes=compare_scripts(baseline_lines(r),lines)
    if changes:
        return f"Master sheet differs from revision {r['number']} — compare and import before generating incremental batches",r["pending"]
    return f"Script revision {r['number']} · {len(r['pending'])} unresolved changed lines",r["pending"]


def incompatible_exports(master,session_lines,regions):
    """Guard against exporting an obsolete session under current asset names."""
    current=index_lines(master)
    by_name={l.name:l for l in session_lines}
    invalid=[]
    for region in regions:
        old=by_name.get(region.name)
        new=current.get(old.id) if old else None
        if new is None or old is None or (old.text,old.character,old.name)!=(new.text,new.character,new.name) or (
            old.resource_path and new.resource_path and old.resource_path!=new.resource_path):
            invalid.append(region.name)
    return tuple(invalid)


@dataclass(frozen=True)
class WorkItem:
    line: Line
    reasons: tuple[str,...]
    file_status: str
    approved: int
    action: str


def worklist(doc,report,language="Original"):
    """Build work from persistent changes and current coverage, never from filenames alone."""
    r=saved_revision(doc,language)
    lines=tuple(row.line for row in report.rows)
    if not r:raise ValueError("Capture the master script baseline before creating incremental batches.")
    if compare_scripts(baseline_lines(r),lines):
        raise ValueError("Master script has changed. Compare and import it before generating batches.")
    files={e.line.id:e for e in report.inventory.entries} if report.inventory else {}
    result=[]
    for row in report.rows:
        line=row.line
        reasons=list(r["pending"].get(line.id,[]))
        file=files.get(line.id)
        status=file.status if file else "Not scanned"
        if row.outdated and not row.approved:reasons.append("Saved takes differ from current script")
        if status=="Missing":reasons.append("Missing audio file")
        if status in ("Check","Duplicate"):reasons.append("Audio placement or validity needs attention")
        if file and file.verification in ("Checksum differs","Outdated receipt","Matches prior export; approval changed","Matches prior export; approval unresolved","Cannot read checksum"):
            reasons.append(file.verification)
        if not reasons:continue
        content=any(x in reasons for x in ("Added","Dialogue changed","Speaker changed","Saved takes differ from current script"))
        path_only=any(x in reasons for x in ("Filename changed","Resource path changed"))
        if row.approved>1:
            action="Choose approved take"
        elif row.approved==1:
            action="Use / verify approved take"
        elif content:
            action="Record / re-record"
        elif path_only:
            action="Check / relocate existing audio"
        elif status=="Missing":
            action="Record or locate audio"
        else:
            action="Inspect existing audio"
        result.append(WorkItem(line,tuple(dict.fromkeys(reasons)),status,row.approved,action))
    return tuple(result)


def recording_entries(items,include_asset_checks=False):
    """Default recording sheets omit approved, ambiguous and placement-only work."""
    allowed={"Record / re-record","Record or locate audio"}
    if include_asset_checks:allowed.update(("Check / relocate existing audio","Inspect existing audio"))
    return [Entry(item.line,"Missing","; ".join(item.reasons)) for item in items if item.action in allowed]
