#!/usr/bin/env python3
"""Speech4Games: align, verify, edit and export game dialogue recordings."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from html.parser import HTMLParser
import math
from pathlib import Path
import re
import struct
import wave


@dataclass(frozen=True)
class Line:
    id: str
    character: str
    text: str
    name: str
    resource_path: str = ""  # Extensionless path from AC's Audio file field, when supplied.


@dataclass(frozen=True)
class Region:
    start: float
    end: float
    name: str


class ScriptParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table = {}
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if len(self.row) >= 2:
                self.table[self.row[0].rstrip(":").strip().casefold()] = self.row[1]
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None


def read_script(path: Path, character: str | None = None) -> list[Line]:
    data = path.read_bytes()
    try:
        html = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        html = data.decode("cp1252")
    parser = ScriptParser()
    parser.feed(html)
    parser.close()
    lines = []
    seen = set()
    for table in parser.tables:
        if "line id" not in table:
            continue
        speaker = table.get("character", "")
        if character and speaker.casefold() != character.casefold():
            continue
        identifier = table["line id"]
        audio_path = table.get("audio file", "").replace("\\", "/").strip()
        audio_path = re.sub(r"\.(wav|ogg|mp3|aiff?|flac)$", "", audio_path, flags=re.I)
        name = audio_path.rsplit("/", 1)[-1]
        resource_path = audio_path if "/" in audio_path else ""
        if not name or not identifier or "line text" not in table:
            raise ValueError(f"Incomplete speech table for line {identifier!r}")
        if (re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
                or name.endswith((".", " "))
                or re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", name, re.I)):
            raise ValueError(f"Unsafe audio filename: {name!r}")
        if name.casefold() in seen:
            raise ValueError(f"Duplicate audio filename: {name}")
        seen.add(name.casefold())
        lines.append(Line(identifier, speaker, table["line text"], name, resource_path))
    if not lines:
        raise ValueError("No matching speech tables found in script.")
    return lines


def weights(lines):
    # A small constant gives short responses and nonverbal cues some time.
    return [2 + len(re.findall(r"\b[\w'-]+\b", line.text)) for line in lines]


def estimate(lines, duration=None, interval=3.0):
    if duration is not None and (not math.isfinite(duration) or duration <= 0):
        raise ValueError("Duration must be positive.")
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("Interval must be positive.")
    w = weights(lines) if duration is not None else [1] * len(lines)
    total = duration if duration is not None else interval * len(lines)
    regions = []
    start = 0.0
    for line, weight in zip(lines, w):
        end = start + total * weight / sum(w)
        regions.append(Region(start, end, line.name))
        start = end
    return regions


def rms_frames(path, frame_seconds=0.02):
    """Read integer PCM WAV in short blocks, measuring all channels."""
    try:
        with wave.open(str(path), "rb") as wav:
            rate, width, channels = wav.getframerate(), wav.getsampwidth(), wav.getnchannels()
            if width not in (1, 2, 3, 4):
                raise ValueError("Unsupported PCM sample width.")
            block = max(1, round(rate * frame_seconds))
            scale = 2 ** (8 * width - 1)
            levels = []
            read_frames = 0
            while data := wav.readframes(block):
                if width == 1:
                    samples = (x - 128 for x in data)
                elif width == 3:
                    samples = (int.from_bytes(data[i:i+3], "little", signed=True)
                               for i in range(0, len(data), 3))
                else:
                    samples = (x[0] for x in struct.iter_unpack("<h" if width == 2 else "<i", data))
                count = len(data) // width
                if not count or count % channels:
                    raise ValueError("Invalid PCM block.")
                power = sum(x*x for x in samples) / count / (scale*scale)
                levels.append(10 * math.log10(max(power, 1e-12)))
                read_frames += count // channels
            if read_frames != wav.getnframes():
                raise ValueError("Incomplete WAV data.")
            return levels, block / rate, read_frames / rate
    except wave.Error as exc:
        raise ValueError("Use an integer PCM WAV (16/24-bit recommended); float WAV is not supported.") from exc


def gap_candidates(levels, step, threshold):
    """Scan once per threshold; retain exact frame-derived silence lengths."""
    first = previous = None
    gaps = []
    for i, level in enumerate(levels):
        if level >= threshold:
            if first is None:
                first = i
            elif i > previous + 1:
                gaps.append(((previous+1)*step, i*step, (i-previous-1)*step))
            previous = i
    if first is None:
        raise ValueError("No speech above threshold. Try a lower dB value.")
    return first*step, (previous+1)*step, gaps


def filter_gaps(candidates, min_gap):
    first,last,gaps = candidates
    return first,last,[(a,b) for a,b,length in gaps if length >= min_gap]


def detect_gaps(levels, step, threshold, min_gap):
    # Preserve the public helper's previous behavior for non-positive minima.
    if min_gap <= 0:
        active = [i for i, level in enumerate(levels) if level >= threshold]
        if not active:
            raise ValueError("No speech above threshold. Try a lower dB value.")
        return active[0]*step, (active[-1]+1)*step, [
            ((left+1)*step, right*step) for left,right in zip(active,active[1:])
            if (right-left-1)*step >= min_gap]
    return filter_gaps(gap_candidates(levels,step,threshold),min_gap)


def fit_regions(lines, levels, step, duration, threshold=-40.0,
                min_gap=0.18, leading=0.1, trailing=0.15, *, _detected=None):
    """Choose ordered silence boundaries using script-length and gap costs."""
    if not all(map(math.isfinite, (threshold, min_gap, leading, trailing))):
        raise ValueError("Audio settings must be finite.")
    if threshold >= 0 or min_gap <= 0 or min(leading, trailing) < 0:
        raise ValueError("Use a negative threshold, positive gap, and nonnegative padding.")
    first, last, gaps = (_detected if _detected is not None else detect_gaps(levels, step, threshold, min_gap))
    last = min(last, duration)
    n = len(lines)
    if len(gaps) < n-1:
        raise ValueError(f"Found only {len(gaps)} possible gaps for {n} lines (need {n-1}). "
                         "Try a shorter minimum gap or a higher threshold, or use estimated labels.")
    if len(gaps) > 400:
        raise ValueError("Too many candidate gaps. Increase minimum gap or use a shorter recording.")
    # Each candidate stores the end of one sound and start of the next.
    nodes = [(first, first), *gaps, (last, last)]
    mids = [(a+b)/2 for a,b in nodes]
    w = weights(lines)
    total_weight = sum(w)
    expected = [(last-first)*x/total_weight for x in w]
    bonuses = [0.35*math.log1p((b-a)/min_gap) for a,b in nodes]
    costs = {0: 0.0}
    history = []
    m = len(nodes)
    for k in range(n):
        next_costs, parents = {}, {}
        targets = [m-1] if k == n-1 else range(k+1, m-(n-k-1))
        expected_length = max(expected[k], 0.02)
        for j in targets:
            best, parent = math.inf, None
            target_start, target_mid, gap_bonus = nodes[j][0], mids[j], bonuses[j]
            # Predecessors were inserted in ascending order in the previous layer.
            for i, cost in costs.items():
                if i >= j:
                    break
                if target_start <= nodes[i][1]:
                    continue
                actual = target_mid-mids[i]
                length_cost = math.log(max(actual, 0.02)/expected_length)**2
                score = cost+length_cost-gap_bonus
                if score < best:
                    best, parent = score, i
            if parent is not None:
                next_costs[j], parents[j] = best, parent
        costs = next_costs
        history.append(parents)
    if m-1 not in costs:
        raise ValueError("Could not find a valid ordered segmentation.")
    chosen = [m-1]
    for parents in reversed(history):
        chosen.append(parents[chosen[-1]])
    chosen.reverse()
    regions = []
    warnings = [f"{len(gaps)} candidate gaps; selected {n-1}. Review every label in Audacity.",
                "Audio content was not checked against the script; omissions or repeated takes can shift labels."]
    for k, line in enumerate(lines):
        i, j = chosen[k:k+2]
        start = max(0.0 if i == 0 else mids[i], nodes[i][1]-leading)
        end = min(duration if j == m-1 else mids[j], nodes[j][0]+trailing)
        regions.append(Region(start, end, line.name))
        ratio = (mids[j]-mids[i])/max(expected[k], 0.02)
        if ratio < 0.45 or ratio > 2.2:
            warnings.append(f"Unusual estimated duration: {line.name} ({end-start:.2f}s)")
    return regions, warnings


def align(lines, audio, **settings):
    levels, step, duration = rms_frames(audio)
    return fit_regions(lines, levels, step, duration, **settings)


def write_labels(path, regions, overwrite=False):
    mode = "w" if overwrite else "x"
    with path.open(mode, encoding="utf-8", newline="\n") as out:
        for region in regions:
            out.write(f"{region.start:.6f}\t{region.end:.6f}\t{region.name}\n")


def gui():
    from review_gui import gui as launch
    launch()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("script", type=Path, nargs="?")
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--output", "-o", type=Path)
    parser.add_argument("--character")
    parser.add_argument("--threshold", type=float, help="Manual threshold (default automatic)")
    parser.add_argument("--min-gap", type=float, help="Manual minimum gap (default automatic)")
    parser.add_argument("--leading", type=float, default=0.10)
    parser.add_argument("--trailing", type=float, default=0.15)
    parser.add_argument("--duration", type=float)
    parser.add_argument("--interval", type=float, default=3)
    parser.add_argument("--estimate", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.script is None:
        gui()
        return
    try:
        lines = read_script(args.script, args.character)
        if args.audio and not args.estimate:
            from alignment import auto_fit, manual_fit
            levels, step, duration = rms_frames(args.audio)
            padding = dict(leading=args.leading, trailing=args.trailing)
            if args.threshold is None and args.min_gap is None:
                result = auto_fit(lines, levels, step, duration, **padding)
            else:
                result = manual_fit(lines, levels, step, duration,
                    threshold=args.threshold if args.threshold is not None else -40,
                    min_gap=args.min_gap if args.min_gap is not None else 0.18, **padding)
            regions = result.regions
            warnings = [f"{result.alternatives} fits; selected {result.threshold:g} dBFS, {result.min_gap:g}s gap.",
                        *result.warnings,
                        *(f"{r.region.name}: {'; '.join(r.flags)}" for r in result.reviews if r.flags)]
        else:
            duration = args.duration
            if args.audio and duration is None:
                duration = rms_frames(args.audio)[2]
            regions = estimate(lines, duration, args.interval)
            warnings = ["Estimated positions only; adjust every label manually."]
        target = args.output or args.script.with_name(args.script.stem+"_labels.txt")
        if target.resolve() == args.script.resolve() or (args.audio and target.resolve() == args.audio.resolve()):
            raise ValueError("Output must not replace an input file.")
        write_labels(target, regions, args.overwrite)
        print(f"Saved {len(regions)} labels to {target}")
        for warning in warnings:
            print("Note:", warning)
    except (OSError, ValueError, EOFError) as exc:
        parser.exit(1, f"Error: {exc}\n")


def launch():
    """Shared entry point for the current and legacy launchers."""
    import sys
    if "--smoke-test" in sys.argv:
        import review_gui, production_gui, recognition_gui, quality_gui, game_gui, revision_gui
        review_gui.gui(smoke_test=True)
    else:
        main()


if __name__ == "__main__":
    import sys
    sys.modules["speech2audacity"] = sys.modules[__name__]
    launch()
