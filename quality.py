"""Read-only, optional PCM quality inspection. No normalization or approval changes."""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass, replace
import math
from pathlib import Path
from statistics import median
import wave

from audio_export import frame_bounds
from audio_tools import decode_pcm
from project import UNASSIGNED


@dataclass(frozen=True)
class QualitySettings:
    near_peak: float=-1.
    activity: float=-40.
    quiet_speech: float=-30.
    quiet_background: float=-50.
    long_silence: float=.7
    level_delta: float=8.
    sample_rate: int=48000
    channels: int=1
    bits: int=24

    def __post_init__(self):
        for name in ("near_peak","activity","quiet_speech","quiet_background"):
            value=getattr(self,name)
            if not math.isfinite(value) or not -120<=value<0:
                raise ValueError(f"{name} must be a negative dBFS value between -120 and 0.")
        if self.quiet_speech<=self.activity:
            raise ValueError("Quiet speech threshold must be above the activity threshold.")
        if not math.isfinite(self.long_silence) or self.long_silence<=0:
            raise ValueError("Long silence must be positive.")
        if not math.isfinite(self.level_delta) or self.level_delta<=0:
            raise ValueError("Level difference must be positive.")
        for name in ("sample_rate","channels","bits"):
            v=getattr(self,name)
            if type(v) is not int or v<0:
                raise ValueError(f"{name} must be a nonnegative integer (0 disables check).")
        if self.bits not in (0,8,16,24,32):
            raise ValueError("Bit depth must be 0, 8, 16, 24 or 32.")


def db_power(power):
    return 10*math.log10(max(power,1e-12))


def db_peak(peak,scale):
    return 20*math.log10(max(peak/scale,1e-6))


@dataclass(frozen=True)
class Metrics:
    peak: float
    rms: float
    active_rms: float|None
    rail_samples: int
    sample_count: int
    quiet_fraction: float
    internal_silence: float
    edge_activity: bool
    quiet_percentile: float


@dataclass(frozen=True)
class TakeQuality:
    index: int
    name: str
    character: str
    state: str
    start: float
    end: float
    metrics: Metrics|None
    flags: tuple[str,...]
    level_difference: float|None=None


@dataclass(frozen=True)
class QualityReport:
    rate: int
    channels: int
    bits: int
    duration: float
    recording: Metrics
    flags: tuple[str,...]
    takes: tuple[TakeQuality,...]
    settings: QualitySettings


class Cancelled(Exception):
    pass


class Accumulator:
    """Combine exact sample statistics and windowed activity without retaining PCM."""
    def __init__(self,scale,activity):
        self.scale=scale
        self.activity=activity
        self.count=self.squares=self.peak=self.rails=0
        self.active_count=self.active_squares=self.quiet_count=0
        self.windows=[]
        self.first_active=False
        self.last_active=False
        self.seen_active=False
        self.quiet_run=self.internal=0

    def add(self,count,squares,peak,rails,level,frames):
        self.count+=count
        self.squares+=squares
        self.peak=max(self.peak,peak)
        self.rails+=rails
        active=level>=self.activity
        if not self.windows:self.first_active=active
        self.last_active=active
        self.windows.append(level)
        if active:
            self.active_count+=count
            self.active_squares+=squares
            if self.seen_active:self.internal=max(self.internal,self.quiet_run)
            self.seen_active=True
            self.quiet_run=0
        else:
            self.quiet_count+=count
            self.quiet_run+=frames

    def finish(self,rate):
        n=max(1,self.count)
        sorted_levels=sorted(self.windows)
        low=sorted_levels[round((len(sorted_levels)-1)*.1)] if sorted_levels else -120.
        return Metrics(db_peak(self.peak,self.scale),
                       db_power(self.squares/n/(self.scale*self.scale)),
                       db_power(self.active_squares/self.active_count/(self.scale*self.scale)) if self.active_count else None,
                       self.rails,self.count,self.quiet_count/n,self.internal/rate,
                       self.first_active or self.last_active,low)


def take_flags(m,settings):
    flags=[]
    if m.rail_samples:flags.append("Full-scale samples (possible clipping)")
    elif m.peak>=settings.near_peak:flags.append("Near full-scale peak")
    if m.active_rms is None:flags.append("No activity above threshold")
    elif m.active_rms<settings.quiet_speech:flags.append("Quiet active audio")
    if m.internal_silence>=settings.long_silence:flags.append("Long internal silence")
    if m.edge_activity:flags.append("Activity at region edge")
    return tuple(flags)


def inspect_audio(path,snapshot,lines,settings=None,cancel=None,progress=None):
    """Scan WAV once, partitioned by export frame boundaries.

    Full-scale sample counts and RMS use actual integer PCM. Activity windows
    are at most 20 ms, reset at region boundaries; lower percentile is only a
    quiet-window proxy, not a measured noise floor or speech classifier.
    """
    settings=settings or QualitySettings()
    takes=[]
    with wave.open(str(path),"rb") as source:
        rate,width,channels=source.getframerate(),source.getsampwidth(),source.getnchannels()
        if width not in (1,2,3,4):raise ValueError("Unsupported integer PCM width.")
        frames=source.getnframes()
        if frames<=0:raise ValueError("Empty recording.")
        scale=2**(width*8-1)
        block=max(1,round(rate*.02))
        chunk=block*max(1,65536//block)
        overall=Accumulator(scale,settings.activity)
        position=0

        def read_until(end,local=None):
            nonlocal position
            while position<end:
                if cancel is not None and cancel.is_set():raise Cancelled()
                n=min(chunk,end-position)
                raw=source.readframes(n)
                if len(raw)!=n*channels*width:raise ValueError("Truncated recording.")
                values=decode_pcm(raw,width)
                for pos in range(0,len(values),block*channels):
                    samples=values[pos:pos+block*channels]
                    count=len(samples)
                    squares=sum(x*x for x in samples)
                    lo,hi=min(samples),max(samples)
                    peak=max(abs(lo),abs(hi))
                    rails=(samples.count(-scale) if lo==-scale else 0)+(samples.count(scale-1) if hi==scale-1 else 0)
                    level=db_power(squares/count/(scale*scale))
                    args=(count,squares,peak,rails,level,count//channels)
                    overall.add(*args)
                    if local is not None:local.add(*args)
                position+=n
                if progress:progress(position,frames)

        for i,slot in enumerate(snapshot.slots):
            region=slot.region
            line=snapshot.line(lines,i)
            try:
                start,end=frame_bounds(region,rate,frames)
            except ValueError:
                takes.append(TakeQuality(i,line.name,line.character,snapshot.states[i],region.start,region.end,None,
                                         ("Invalid or sub-sample region; adjust boundaries",)))
                continue
            if start<position:raise ValueError("Overlapping regions cannot be inspected.")
            read_until(start)
            local=Accumulator(scale,settings.activity)
            read_until(end,local)
            m=local.finish(rate)
            takes.append(TakeQuality(i,line.name,line.character,snapshot.states[i],region.start,region.end,m,take_flags(m,settings)))
        read_until(frames)
        if cancel is not None and cancel.is_set():raise Cancelled()
        recording=overall.finish(rate)
    # Compare active RMS with the same character's non-rejected takes only.
    groups=defaultdict(list)
    for t in takes:
        if (snapshot.assignments[t.index]!=UNASSIGNED and t.state!="Missing" and t.metrics is not None
                and t.metrics.active_rms is not None):
            groups[t.character].append(t.metrics.active_rms)
    centers={k:median(v) for k,v in groups.items() if len(v)>=3}
    adjusted=[]
    for t in takes:
        if (snapshot.assignments[t.index]!=UNASSIGNED and t.state!="Missing" and t.character in centers
                and t.metrics is not None and t.metrics.active_rms is not None):
            delta=t.metrics.active_rms-centers[t.character]
            flags=t.flags+(( "Level differs from character median",) if abs(delta)>=settings.level_delta else ())
            t=replace(t,level_difference=delta,flags=flags)
        adjusted.append(t)
    flags=[]
    for value,target,label in ((rate,settings.sample_rate,"sample rate"),(channels,settings.channels,"channel count"),(width*8,settings.bits,"bit depth")):
        if target and value!=target:flags.append(f"Unexpected {label}: {value} (target {target})")
    if recording.rail_samples:flags.append("Full-scale samples in recording (possible clipping)")
    elif recording.peak>=settings.near_peak:flags.append("Recording peak near full scale")
    if recording.quiet_percentile>settings.quiet_background:flags.append("Quiet-window level above target (possible noise or insufficient silence)")
    if recording.active_rms is None:flags.append("No activity above threshold in recording")
    return QualityReport(rate,channels,width*8,frames/rate,recording,tuple(flags),tuple(adjusted),settings)


def write_quality_csv(path,report):
    def safe(x):
        text=str(x)
        return "'"+text if text.lstrip().startswith(("=","+","-","@")) or text.startswith(("\t","\r","\n")) else text
    def number(x):
        return "" if x is None else round(x,3)
    def row(kind,name,character,state,start,end,m,delta,flags):
        return [kind,safe(name),safe(character),state,start,end,number(m.peak) if m else "",
                number(m.rms) if m else "",number(m.active_rms) if m else "",
                m.rail_samples if m else "",m.sample_count if m else "",
                number(m.quiet_fraction*100) if m else "",number(m.internal_silence) if m else "",
                number(m.quiet_percentile) if m else "",number(delta),safe("; ".join(flags)),
                report.rate,report.channels,report.bits]
    with Path(path).open("x",encoding="utf-8-sig",newline="") as out:
        writer=csv.writer(out)
        writer.writerow(("Scope","Filename","Character","Review status","Start s","End s","Peak dBFS","RMS dBFS",
                         "Active RMS dBFS","Full-scale samples","Samples","Quiet percent","Internal silence s",
                         "Quiet-window p10 dBFS","Character median difference dB","Warnings","Sample rate","Channels","Bits"))
        writer.writerow(row("Recording","","","",0,report.duration,report.recording,None,report.flags))
        for t in report.takes:
            writer.writerow(row("Take",t.name,t.character,t.state,t.start,t.end,t.metrics,t.level_difference,t.flags))
