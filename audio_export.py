"""Lossless region slicing and Windows-compatible preview WAV generation."""
from __future__ import annotations

from dataclasses import replace
import math
from pathlib import Path
import re
import wave


def edit_region(regions, index, start, end, duration):
    """Return a changed region list, retaining names/order and preventing overlap."""
    if not 0 <= index < len(regions):
        raise ValueError("Invalid region index.")
    if not all(math.isfinite(x) for x in (start, end, duration)):
        raise ValueError("Times must be finite.")
    lower = regions[index-1].end if index else 0
    upper = regions[index+1].start if index+1 < len(regions) else duration
    if not lower <= start < end <= upper:
        raise ValueError(f"Region must have positive length and stay between {lower:.6f} and {upper:.6f} seconds.")
    result = list(regions)
    result[index] = replace(result[index], start=start, end=end)
    return result


def frame_bounds(region, rate, count):
    if not all(math.isfinite(x) for x in (region.start, region.end)):
        raise ValueError("Region times must be finite.")
    # Allow sub-sample rounding at the recording end.
    if region.start < 0 or region.end <= region.start or region.end > (count+0.5)/rate:
        raise ValueError(f"Region outside recording: {region.name}")
    start = round(region.start*rate)
    end = min(count,round(region.end*rate))
    if not 0 <= start < end <= count:
        raise ValueError(f"Empty or invalid region: {region.name}")
    return start,end


def _write_clip(source, output, start, end, preview=False):
    width=source.getsampwidth()
    channels=source.getnchannels()
    source.setpos(start)
    with wave.open(output,"wb") as target:
        target.setnchannels(channels)
        target.setsampwidth(2 if preview else width)
        target.setframerate(source.getframerate())
        remaining=end-start
        while remaining:
            n=min(remaining,65536)
            data=source.readframes(n)
            if len(data)!=n*channels*width:
                raise ValueError("Recording ended unexpectedly.")
            if preview and width!=2:
                if width==1:
                    data=b"".join(bytes((0,(sample-128)&255)) for sample in data)
                else:
                    # Take the two high bytes of signed little-endian PCM.
                    data=b"".join(data[i+width-2:i+width] for i in range(0,len(data),width))
            target.writeframesraw(data)
            remaining-=n


def preview_wav(source_path, target_path, region):
    if Path(source_path).resolve()==Path(target_path).resolve():
        raise ValueError("Preview cannot replace the recording.")
    with wave.open(str(source_path),"rb") as source:
        start,end=frame_bounds(region,source.getframerate(),source.getnframes())
        _write_clip(source,str(target_path),start,end,preview=True)


def export_wavs(source_path, directory, regions):
    """Create new WAV files only; preserve PCM samples, sample rate and channels.

    Preflight every name/boundary and refuse existing files (case-insensitive).
    Remove files created by this invocation if an exception interrupts export.
    """
    source_path=Path(source_path)
    directory=Path(directory)
    if not directory.is_dir():
        raise ValueError("Choose an existing output directory.")
    regions=list(regions)
    if not regions:
        raise ValueError("No regions to export.")
    existing={p.name.casefold() for p in directory.iterdir()}
    planned=[]
    seen=set()
    created=[]
    try:
        with wave.open(str(source_path),"rb") as source:
            rate,count=source.getframerate(),source.getnframes()
            previous=0
            for region in regions:
                name=region.name
                if (not name or name.endswith((".", " ")) or
                    re.search(r'[<>:"/\\|?*\x00-\x1f]',name) or
                    re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",name,re.I)):
                    raise ValueError(f"Unsafe audio filename: {name!r}")
                filename=name+".wav"
                key=filename.casefold()
                target=directory/filename
                if key in seen:
                    raise ValueError(f"Duplicate filename: {filename}")
                if key in existing or target.resolve()==source_path.resolve():
                    raise FileExistsError(f"Already exists: {target}. Choose an empty output folder.")
                seen.add(key)
                start,end=frame_bounds(region,rate,count)
                if start<previous:
                    raise ValueError(f"Overlapping or out-of-order region: {name}")
                previous=end
                planned.append((target,start,end))
            for target,start,end in planned:
                # Exclusive creation also guards against a file appearing after preflight.
                with target.open("xb") as handle:
                    created.append(target)
                    _write_clip(source,handle,start,end)
    except Exception:
        for path in created:
            try:
                path.unlink()
            except OSError:
                pass
        raise
    return created
