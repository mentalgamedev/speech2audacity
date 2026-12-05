"""Read-only inventory of expected voice files and generation of recording batches."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import csv
from html import escape
from pathlib import Path
import wave

from speech2audacity import Line, read_script

AUDIO_EXTENSIONS=frozenset((".wav",".ogg",".mp3",".aif",".aiff",".flac"))
STATUSES=("Present","Missing","Check","Duplicate")
REPORT_COLUMNS=("Character","Line ID","Filename","Dialogue","Status","Detail","Files","Expected AC path","Export verification")


@dataclass(frozen=True)
class Entry:
    line: Line
    status: str
    detail: str
    files: tuple[Path,...]=()
    expected: str=""
    verification: str=""


@dataclass(frozen=True)
class Inventory:
    entries: tuple[Entry,...]
    orphans: tuple[Path,...]
    root: Path

    def summary(self,character=None):
        rows=[e for e in self.entries if character is None or e.line.character==character]
        return {s:sum(e.status==s for e in rows) for s in STATUSES}

    @property
    def characters(self):
        return sorted({e.line.character for e in self.entries},key=str.casefold)

    def select(self,character=None,status=None,query=""):
        query=query.strip().casefold()
        return [e for e in self.entries
                if (character is None or e.line.character==character)
                and (status is None or e.status==status)
                and (not query or query in " ".join((e.line.id,e.line.name,e.line.text,e.line.character)).casefold())]


def audio_detail(path):
    if path.suffix.casefold()!=".wav":
        return False,"Non-WAV audio; format and content not verified"
    try:
        with wave.open(str(path),"rb") as w:
            count=w.getnframes()
            if count<=0 or w.getframerate()<=0:
                return False,"Empty WAV"
            w.setpos(count-1)
            if len(w.readframes(1))!=w.getnchannels()*w.getsampwidth():
                return False,"Truncated WAV"
            return True,f"{count/w.getframerate():.2f}s · {w.getframerate()} Hz · {w.getsampwidth()*8}-bit PCM · {w.getnchannels()} ch"
    except (OSError,ValueError,EOFError,wave.Error) as exc:
        return False,f"Unreadable PCM WAV: {exc}"


def scan(lines,directory,recursive=False):
    """Match expected filename stems; never modify, delete or move audio files.

    Exact case and a single readable PCM WAV are required for Present. Recursion
    is opt-in because multiple languages or recording sessions may share names.
    """
    lines=tuple(lines)
    if not lines: raise ValueError("A nonempty master script is required.")
    names=[line.name.casefold() for line in lines]
    if len(set(names))!=len(names): raise ValueError("Duplicate script filenames.")
    root=Path(directory).resolve()
    if not root.is_dir(): raise ValueError("Choose an existing speech directory.")
    index=defaultdict(list)
    paths=root.rglob("*") if recursive else root.iterdir()
    for path in paths:
        if path.is_file() and path.suffix.casefold() in AUDIO_EXTENSIONS:
            index[path.stem.casefold()].append(path)
    entries=[]
    for line in lines:
        matches=tuple(sorted(index.pop(line.name.casefold(),[]),key=lambda p:str(p).casefold()))
        if not matches:
            entries.append(Entry(line,"Missing","No matching audio file"))
        elif len(matches)>1:
            entries.append(Entry(line,"Duplicate","Multiple matching files; choose the correct recording",matches))
        else:
            p=matches[0]
            ok,detail=audio_detail(p)
            if p.stem!=line.name:
                ok=False
                detail="Filename case differs from script; "+detail
            if p.parent!=root:
                ok=False
                detail="Nested path; verify AC runtime audio path; "+detail
            entries.append(Entry(line,"Present" if ok else "Check",detail,matches))
    orphans=tuple(sorted((p for group in index.values() for p in group),key=lambda p:str(p).casefold()))
    return Inventory(tuple(entries),orphans,root)


def write_report(path,inventory):
    """UTF-8 CSV, safe for spreadsheet import (neutralize formula-like cells)."""
    def safe(value):
        s=str(value)
        return "'"+s if s.lstrip().startswith(("=","+","-","@")) or s.startswith(("\t","\r","\n")) else s
    with Path(path).open("x",encoding="utf-8-sig",newline="") as handle:
        out=csv.writer(handle)
        out.writerow(REPORT_COLUMNS)
        for e in inventory.entries:
            out.writerow([safe(x) for x in (e.line.character,e.line.id,e.line.name,e.line.text,
                         e.status,e.detail,"; ".join(str(p.relative_to(inventory.root)) for p in e.files),e.expected or e.line.resource_path,e.verification)])
        for p in inventory.orphans:
            out.writerow(["","",safe(p.name),"","Orphan","Not in supplied master script",safe(p.relative_to(inventory.root)),"",""])


def script_html(lines,title="Recording batch"):
    """Generate an AC-compatible subset, with unchanged IDs and names."""
    parts=["<!doctype html><html><head><meta charset=\"utf-8\"><title>",
           escape(title),"</title><style>body{font-family:Arial,sans-serif;max-width:900px;margin:2em auto}table{border-collapse:collapse;width:100%;margin-bottom:1em}td{border:1px solid #ccc;padding:.4em}td:first-child{width:9em;font-weight:bold}</style></head><body><h1>",
           escape(title),"</h1>"]
    for line in lines:
        parts.append("<table>")
        for key,value in (("Line ID",line.id),("Character",line.character),
                          ("Line text",line.text),("Audio file",line.resource_path or line.name)):
            parts.append(f"<tr><td>{escape(key)}:</td><td>{escape(value)}</td></tr>")
        parts.append("</table>")
    parts.append("</body></html>")
    return "".join(parts)


def create_batches(directory,entries,max_lines=100,by_character=True):
    """Write AC-compatible HTML subsets in original script order, without overwriting."""
    if type(max_lines) is not int or not 1<=max_lines<=400:
        raise ValueError("Batch size must be 1–400 lines.")
    root=Path(directory).resolve()
    if not root.is_dir(): raise ValueError("Choose an existing batch output directory.")
    entries=list(entries)
    if not entries: raise ValueError("No matching dialogue to batch.")
    groups={}
    for e in entries:
        groups.setdefault(e.line.character if by_character else "Mixed cast",[]).append(e.line)
    plan=[]
    number=0
    existing={p.name.casefold() for p in root.iterdir()}
    for character,lines in groups.items():
        for start in range(0,len(lines),max_lines):
            number+=1
            path=root/f"recording_batch_{number:03d}.html"
            if path.name.casefold() in existing:
                raise FileExistsError(f"Already exists: {path.name}. Use a separate output folder.")
            plan.append((path,script_html(lines[start:start+max_lines],f"Recording batch {number:03d} — {character}")))
    created=[]
    try:
        for path,html in plan:
            with path.open("x",encoding="utf-8",newline="\n") as out:
                created.append(path)
                out.write(html)
    except Exception:
        for path in created:
            try: path.unlink()
            except OSError: pass
        raise
    return tuple(created)
