"""Reproducible, synthetic end-to-end benchmark; no proprietary recordings."""
from __future__ import annotations
import argparse
from pathlib import Path
import random
from statistics import median
import tempfile
from time import perf_counter
import wave

from audio_tools import analyze_pcm,read_peaks
from speech2audacity import Line,rms_frames
from alignment import auto_fit
from benchmark_reference import auto_fit as legacy_auto
from project import fingerprint


def fixture(path,n):
    rng=random.Random(37)
    rate=48000
    lines=[]
    # 24-bit signed mono PCM, variable durations and some within-line pauses.
    tone=b"".join((int(1_500_000*((i%48)-24)/24)).to_bytes(3,"little",signed=True) for i in range(960))
    quiet=b"\0"*(960*3)
    with wave.open(str(path),"wb") as w:
        w.setparams((1,3,rate,0,"NONE","not compressed"))
        for i in range(n):
            words=rng.randrange(1,8)
            lines.append(Line(str(i),"Actor","word "*words,f"Actor{i}"))
            w.writeframesraw(tone*(12+words*4))
            if i%4==0:w.writeframesraw(quiet*8+tone*8)
            w.writeframesraw(quiet*24)
    return lines


def baseline(path,lines):
    fingerprint(path)
    levels,step,duration=rms_frames(path)
    aligned=legacy_auto(lines,levels,step,duration)
    return aligned,read_peaks(path)


def optimized(path,lines):
    fingerprint(path)
    pcm=analyze_pcm(path)
    return auto_fit(lines,pcm.levels,pcm.step,pcm.duration),pcm.peaks


def measure(fn,*args):
    start=perf_counter()
    result=fn(*args)
    return perf_counter()-start,result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lines",type=int,nargs="+",default=[37,100,200,400])
    parser.add_argument("--repeat",type=int,default=1)
    args=parser.parse_args()
    if args.repeat<1 or any(n<1 or n>400 for n in args.lines):
        parser.error("Use 1–400 lines and at least one repetition.")
    print("Lines | v1.0 seconds | v1.1 seconds | speedup | exact output",flush=True)
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/"synthetic.wav"
        for n in args.lines:
            lines=fixture(path,n)
            times_a,times_b=[],[]
            for i in range(args.repeat):
                a,old=measure(baseline,path,lines)
                b,new=measure(optimized,path,lines)
                if old!=new:
                    raise RuntimeError(f"Alignment or peaks changed for {n} lines")
                times_a.append(a)
                times_b.append(b)
            a,b=median(times_a),median(times_b)
            print(f"{n} | {a:.3f} | {b:.3f} | {a/b:.2f}x | yes",flush=True)


if __name__=="__main__":
    main()
