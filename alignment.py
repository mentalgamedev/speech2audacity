"""Automatic alignment and review diagnostics; no speech recognition."""
from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median

from speech2audacity import Line, Region, gap_candidates, filter_gaps, fit_regions, weights


@dataclass(frozen=True)
class Review:
    region: Region
    flags: tuple[str, ...]


@dataclass(frozen=True)
class Analysis:
    reviews: tuple[Review, ...]
    threshold: float
    min_gap: float
    alternatives: int
    warnings: tuple[str, ...]

    @property
    def regions(self):
        return [r.region for r in self.reviews]


def quantile(values, q):
    return values[round((len(values)-1)*q)]


def assess(lines, regions, levels, step, threshold, min_gap, alternatives=()):
    """Heuristic review flags, not calibrated confidence or content checks."""
    durations = [r.end-r.start for r in regions]
    w = weights(lines)
    speed = median(d/x for d,x in zip(durations,w))
    reviews = []
    for i, (line, region, duration, weight) in enumerate(zip(lines, regions, durations, w)):
        flags = []
        ratio = duration/max(0.01, speed*weight)
        if ratio < 0.45 or ratio > 2.2:
            flags.append("Unusual duration")
        if duration < 0.18:
            flags.append("Very short region")
        start = max(0, round(region.start/step))
        end = min(len(levels), max(start+1, round(region.end/step)))
        if not any(x >= threshold for x in levels[start:end]):
            flags.append("No detected sound")
        if any(max(abs(region.start-other[i].start), abs(region.end-other[i].end)) > 0.25
               for other in alternatives):
            flags.append("Alternative boundaries")
        if i and region.start-regions[i-1].end < 0.02:
            flags.append("Little space before")
        reviews.append(Review(region, tuple(flags)))
    return tuple(reviews)


def _score(lines, regions, levels, step, reference, prefix=None):
    """Compare fits on a common scale, penalizing missed audible frames."""
    # A quiet reference is held constant across candidates.
    # Duration cost uses actual sound spans, not candidate-specific gap units.
    w = weights(lines)
    durations = [max(0.02, r.end-r.start) for r in regions]
    pace = median(d/x for d,x in zip(durations,w))
    mismatch = sum(min(4, math.log(d/max(0.01, pace*x))**2)
                   for d,x in zip(durations,w))/len(w)
    if prefix is None:
        prefix = active_prefix(levels,reference)
    covered = 0
    for r in regions:
        a = max(0, math.floor(r.start/step))
        b = min(len(levels), math.ceil(r.end/step))
        if a < b:
            covered += prefix[b]-prefix[a]
    loss = max(0, prefix[-1]-covered)/max(1,prefix[-1])
    # Prefer cuts with low levels at the midpoint between adjacent regions.
    cuts = []
    for a,b in zip(regions,regions[1:]):
        mid = (a.end+b.start)/2
        idx = min(len(levels)-1, max(0, round(mid/step)))
        neighborhood = levels[max(0,idx-2):idx+3]
        cuts.append(sum(x >= reference for x in neighborhood)/len(neighborhood))
    return mismatch + 8*loss + (sum(cuts)/max(1,len(cuts)))*0.7


def active_prefix(levels,reference):
    prefix=[0]
    for level in levels:
        prefix.append(prefix[-1]+(level>=reference))
    return prefix


def auto_fit(lines, levels, step, duration, leading=0.1, trailing=0.15):
    if not lines or not levels or not math.isfinite(step) or step <= 0 or duration <= 0:
        raise ValueError("A nonempty script and recording are required.")
    if not all(math.isfinite(x) and x >= 0 for x in (leading,trailing)):
        raise ValueError("Padding must be finite and nonnegative.")
    sorted_levels = sorted(levels)
    loud = quantile(sorted_levels, 0.95)
    quiet = quantile(sorted_levels, 0.15)
    if max(levels) <= -100:
        raise ValueError("Recording contains no detectable sound.")
    # Relative thresholds support quiet recordings and varying noise floors.
    thresholds = sorted({round(max(-100,min(-5,x)),1) for x in
                         (loud-30,loud-22,loud-15,quiet+8,-50,-40,-30)})
    reference = max(-100,min(loud-18, max(quiet+6,loud-35)))
    configs = []
    need = len(lines)-1
    max_found = 0
    detected={}
    for threshold in thresholds:
        try:
            candidates=gap_candidates(levels,step,threshold)
        except ValueError:
            continue
        for gap in (0.12,0.20,0.32,0.50,0.80):
            result=filter_gaps(candidates,gap)
            count = len(result[2])
            max_found = max(max_found,count)
            if need <= count <= 400:
                # Favor a modest surplus, but keep diverse threshold options.
                priority = abs(count-need)/max(1,need) + 0.025*abs(threshold-reference)
                configs.append((priority,threshold,gap,count))
                detected[threshold,gap]=result
    if not configs:
        raise ValueError(f"No usable automatic segmentation ({max_found} maximum candidate gaps, "
                         f"{need} needed). Try manual settings or estimated labels.")
    configs.sort()
    # Bound runtime and avoid evaluating the same gap count at one threshold.
    selected, seen = [], set()
    for config in configs:
        _,threshold,gap,count = config
        key = (threshold,count)
        if key in seen:
            continue
        seen.add(key)
        selected.append(config)
        if len(selected) >= 8:
            break
    fits = []
    prefix=active_prefix(levels,reference)
    for _,threshold,gap,_ in selected:
        try:
            regions,warnings = fit_regions(lines,levels,step,duration,threshold,gap,leading,trailing,_detected=detected[threshold,gap])
        except ValueError:
            continue
        score = _score(lines,regions,levels,step,reference,prefix)
        fits.append((score,threshold,gap,regions,warnings))
    if not fits:
        raise ValueError("Automatic fitting found no valid ordered alignment. Try manual settings.")
    fits.sort(key=lambda f:f[0])
    score,threshold,gap,regions,warnings = fits[0]
    # Similar-scoring candidates indicate boundary uncertainty, not wrong words.
    alternatives = [f[3] for f in fits[1:] if f[0] <= score+0.20]
    reviews = assess(lines,regions,levels,step,threshold,gap,alternatives)
    return Analysis(reviews,threshold,gap,len(fits),tuple(warnings))


def manual_fit(lines, levels, step, duration, threshold=-40, min_gap=0.18,
               leading=0.1,trailing=0.15):
    regions,warnings = fit_regions(lines,levels,step,duration,threshold,min_gap,leading,trailing)
    return Analysis(assess(lines,regions,levels,step,threshold,min_gap),
                    threshold,min_gap,1,tuple(warnings))
