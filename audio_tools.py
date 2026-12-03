"""Sample-peak visualization, silence snapping and optional PCM export processing."""
from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
import os
from pathlib import Path
import shutil
import struct
import tempfile
import wave

from audio_export import export_wavs


def samples(data,width):
    if width==1:
        return (x-128 for x in data)
    if width in (2,4):
        return (x[0] for x in struct.iter_unpack("<h" if width==2 else "<i",data))
    if width==3:
        return (int.from_bytes(data[i:i+3],"little",signed=True) for i in range(0,len(data),3))
    raise ValueError("Unsupported PCM width.")


@dataclass
class Peaks:
    low: array
    high: array
    step: float

    def columns(self,start,span,width):
        for x in range(width):
            a=max(0,math.floor((start+x*span/width)/self.step))
            b=min(len(self.low),max(a+1,math.ceil((start+(x+1)*span/width)/self.step)))
            if a>=b:
                yield 0.,0.
            else:
                yield min(self.low[a:b]),max(self.high[a:b])


def read_peaks(path):
    """Signed extrema of real PCM samples, combined across channels in short buckets."""
    low,high=array("f"),array("f")
    with wave.open(str(path),"rb") as source:
        rate,width,channels=source.getframerate(),source.getsampwidth(),source.getnchannels()
        if width not in (1,2,3,4):
            raise ValueError("Unsupported PCM width.")
        # Bound cache size for long recordings while retaining fine detail in typical sessions.
        block=max(32,math.ceil(source.getnframes()/500_000))
        scale=2**(8*width-1)
        read=0
        while data:=source.readframes(block):
            if len(data)%(width*channels): raise ValueError("Incomplete PCM frame.")
            values=list(samples(data,width))
            low.append(min(values)/scale)
            high.append(max(values)/scale)
            read+=len(data)//(width*channels)
        if read!=source.getnframes(): raise ValueError("Incomplete WAV data.")
        return Peaks(low,high,block/rate)


def snap_time(time,levels,step,threshold=-45.,radius=.15,edge="start"):
    """Snap to a nearby quiet frame; prefer the closest quiet point, not a distant gap."""
    if not levels or step<=0 or radius<=0: return time
    if edge not in ("start","end"): raise ValueError("Invalid edge.")
    first=max(0,math.floor((time-radius)/step))
    last=min(len(levels)-1,math.ceil((time+radius)/step))
    candidates=[]
    for i in range(first,last+1):
        if levels[i]<=threshold:
            # Frame edges preserve the quiet frame on the appropriate side of speech.
            t=(i+1)*step if edge=="start" else i*step
            if abs(t-time)<=radius:
                candidates.append((abs(t-time),levels[i],t))
    return min(candidates)[2] if candidates else time


@dataclass(frozen=True)
class ExportOptions:
    mono: bool=False
    bits: int=0  # 0 preserves source width
    fade_ms: float=0.
    existing: str="fail"

    def __post_init__(self):
        if self.bits not in (0,16,24,32): raise ValueError("Unsupported export bit depth.")
        if not math.isfinite(self.fade_ms) or not 0<=self.fade_ms<=1000:
            raise ValueError("Fade must be between 0 and 1000 ms.")
        if self.existing not in ("fail","skip","replace"):
            raise ValueError("Invalid existing-file policy.")


def process_clip(source_path,target_path,options):
    """Optional linear fades, arithmetic-mean mono, PCM quantization (no dither)."""
    with wave.open(str(source_path),"rb") as src:
        rate,channels,width,count=src.getframerate(),src.getnchannels(),src.getsampwidth(),src.getnframes()
        out_width=options.bits//8 if options.bits else width
        out_channels=1 if options.mono else channels
        if width==out_width and channels==out_channels and options.fade_ms==0:
            shutil.copyfile(source_path,target_path)
            return
        scale=2**(8*width-1)
        out_scale=2**(8*out_width-1)
        fade=min(count//2,round(rate*options.fade_ms/1000))
        def encode(value):
            v=max(-out_scale,min(out_scale-1,round(value*out_scale/scale)))
            return bytes((v+128,)) if out_width==1 else v.to_bytes(out_width,"little",signed=True)
        with wave.open(str(target_path),"wb") as dst:
            dst.setparams((out_channels,out_width,rate,0,"NONE","not compressed"))
            position=0
            while position<count:
                n=min(4096,count-position)
                raw=src.readframes(n)
                if len(raw)!=n*channels*width: raise ValueError("Incomplete audio clip.")
                it=iter(samples(raw,width))
                out=bytearray()
                for j in range(n):
                    frame=tuple(next(it) for _ in range(channels))
                    if options.mono: frame=(sum(frame)/channels,)
                    gain=1.
                    if fade:
                        k=position+j
                        gain=min(1.,k/fade,(count-1-k)/fade)
                    for value in frame:
                        out.extend(encode(value*gain))
                dst.writeframesraw(out)
                position+=n


@dataclass(frozen=True)
class ExportResult:
    written: tuple[Path,...]
    skipped: tuple[Path,...]
    replaced: tuple[Path,...]


def export_processed(source,directory,regions,options=ExportOptions()):
    """Stage/validate all clips first; never silently overwrite. Replacements are atomic per file."""
    source=Path(source).resolve()
    directory=Path(directory).resolve()
    if not directory.is_dir(): raise ValueError("Choose an existing output folder.")
    regions=list(regions)
    if not regions: raise ValueError("No regions to export.")
    existing={}
    for path in directory.iterdir():
        existing.setdefault(path.name.casefold(),[]).append(path)
    written,skipped,replaced=[],[],[]
    with tempfile.TemporaryDirectory(prefix=".s2a-export-",dir=directory) as tmp:
        temp=Path(tmp)
        raw=temp/"raw"
        raw.mkdir()
        # Existing exporter validates filenames, time bounds, duplicates and chronology.
        clips=export_wavs(source,raw,regions)
        plan=[]
        for clip in clips:
            target=directory/clip.name
            found=existing.get(clip.name.casefold(),[])
            if found:
                if options.existing=="fail":
                    raise FileExistsError(f"Already exists: {found[0]}")
                if options.existing=="skip":
                    skipped.extend(found[:1])
                    continue
                if len(found)!=1 or found[0].name!=clip.name or found[0].is_symlink() or not found[0].is_file():
                    raise ValueError(f"Cannot safely replace ambiguous/non-regular target: {target}")
                if target.samefile(source):
                    raise ValueError("Cannot replace the source recording.")
            processed=clip
            if options.mono or options.bits or options.fade_ms:
                processed=temp/clip.name
                process_clip(clip,processed,options)
            plan.append((processed,target,bool(found)))
        try:
            for clip,target,replace_existing in plan:
                if replace_existing:
                    if target.is_symlink() or not target.is_file() or target.samefile(source):
                        raise ValueError(f"Replacement target changed or is unsafe: {target}")
                    os.replace(clip,target)
                    replaced.append(target)
                else:
                    with target.open("xb") as handle:
                        written.append(target)
                        with clip.open("rb") as src:
                            shutil.copyfileobj(src,handle)
        except Exception as exc:
            # New outputs can be removed; replacements have already been explicitly authorized.
            for path in written:
                try: path.unlink()
                except OSError: pass
            if replaced:
                raise RuntimeError(f"Export stopped after {len(replaced)} replacement(s): {exc}. "
                                   "Those replacements were completed; remaining files were not replaced.") from exc
            raise
    return ExportResult(tuple(written+replaced),tuple(skipped),tuple(replaced))
