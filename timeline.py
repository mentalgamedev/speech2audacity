"""Pure timeline calculations and local user preferences."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import tempfile


@dataclass(frozen=True)
class View:
    start: float
    span: float
    duration: float

    @classmethod
    def full(cls, duration):
        duration=max(.001,float(duration))
        return cls(0.,duration,duration)

    def at(self, fraction):
        return self.start + max(0.,min(1.,fraction))*self.span

    def position(self, time):
        return (time-self.start)/self.span

    def move(self, start):
        return View(max(0.,min(start,self.duration-self.span)),self.span,self.duration)

    def zoom(self, factor, fraction=.5):
        if not math.isfinite(factor) or factor<=0:
            raise ValueError("Zoom factor must be positive.")
        fraction=max(0.,min(1.,fraction))
        span=min(self.duration,max(min(.25,self.duration),self.span/factor))
        return View(0.,span,self.duration).move(self.at(fraction)-span*fraction)

    def reveal(self, start, end):
        if start>=self.start and end<=self.start+self.span:
            return self
        return self.move((start+end-self.span)/2)


def drag_bounds(regions,index,edge,time,duration,minimum=.02):
    """Clamp a dragged edge without crossing a neighbor or collapsing the region."""
    if edge not in ("start","end") or not 0<=index<len(regions):
        raise ValueError("Invalid edge.")
    if not math.isfinite(time):
        raise ValueError("Invalid time.")
    r=regions[index]
    minimum=min(minimum,r.end-r.start)
    if edge=="start":
        lower=regions[index-1].end if index else 0.
        return max(lower,min(time,r.end-minimum)),r.end
    upper=regions[index+1].start if index+1<len(regions) else duration
    return r.start,min(upper,max(time,r.start+minimum))


def settings_path():
    if os.name=="nt":
        base=Path(os.environ.get("APPDATA",str(Path.home()/ "AppData"/"Roaming")))
    else:
        base=Path(os.environ.get("XDG_CONFIG_HOME",str(Path.home()/".config")))
    return base/"speech2audacity"/"settings.json"


def load_settings(path=None):
    try:
        data=json.loads(Path(path or settings_path()).read_text(encoding="utf-8"))
        return {k:v for k,v in data.items() if isinstance(k,str) and isinstance(v,str)} if isinstance(data,dict) else {}
    except (OSError,ValueError):
        return {}


def save_settings(values,path=None):
    path=Path(path or settings_path())
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,delete=False) as handle:
            temp=Path(handle.name)
            json.dump(values,handle,indent=2,ensure_ascii=False)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
