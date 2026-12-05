"""Game-specific recovery sidecars, bound to the exact saved game revision."""
from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile

from game_project import validate_game,put_session,get_session
from project import fingerprint


def recovery_file(path):
    path=Path(path).resolve()
    return path.with_suffix(path.suffix+".recovery")


def write_recovery(path,doc,data,snapshot,output):
    path=Path(path).resolve()
    # Do not silently recover against changes from another process.
    import hashlib
    payload=path.read_bytes()
    saved=json.loads(payload.decode("utf-8"))
    if saved!=doc:raise ValueError("Game changed on disk; save or reopen before recovery.")
    updated,key=put_session(doc,path,data,snapshot,output,data.get("game_session_id"))
    sidecar=recovery_file(path)
    from game_project import protected_sources
    if sidecar.is_symlink() or any(sidecar.resolve()==p or (sidecar.exists() and p.exists() and sidecar.samefile(p)) for p in protected_sources(updated,path)):
        raise ValueError("Recovery path overlaps a protected source or link.")
    if sidecar.exists():
        existing=json.loads(sidecar.read_text(encoding="utf-8"))
        if existing.get("format")!="Speech4Games recovery":
            raise ValueError("Recovery path contains an unrelated file.")
    obj={"format":"Speech4Games recovery","version":1,"base":hashlib.sha256(payload).hexdigest(),
         "game":updated,"session":key}
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as handle:
            tmp=Path(handle.name)
            json.dump(obj,handle,ensure_ascii=False,allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        if path.read_bytes()!=payload:raise ValueError("Game changed during recovery save.")
        tmp.replace(sidecar)
    finally:
        if tmp:tmp.unlink(missing_ok=True)
    return sidecar


def read_recovery(path):
    path=Path(path).resolve()
    obj=json.loads(recovery_file(path).read_text(encoding="utf-8"))
    if obj.get("format")!="Speech4Games recovery" or obj.get("version")!=1:
        raise ValueError("Invalid game recovery file.")
    if obj.get("base")!=fingerprint(path):
        raise ValueError("Recovery belongs to a different saved game revision. Retained for manual inspection.")
    doc=validate_game(obj["game"])
    key=obj["session"]
    if not get_session(doc,key):raise ValueError("Recovery session missing.")
    return doc,key


def clear_recovery(path):
    sidecar=recovery_file(path)
    if not sidecar.is_file():return
    try:
        obj=json.loads(sidecar.read_text(encoding="utf-8"))
        if obj.get("format")=="Speech4Games recovery":sidecar.unlink()
    except (OSError,ValueError,AttributeError):pass
