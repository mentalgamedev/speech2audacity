"""Frozen v1.0 alignment implementation for equivalence tests and benchmarks."""
import math
from statistics import median
from speech2audacity import weights, Region
from alignment import assess, Analysis, quantile

def detect_gaps(levels, step, threshold, min_gap):
    active = [i for i, level in enumerate(levels) if level >= threshold]
    if not active:
        raise ValueError("No speech above threshold. Try a lower dB value.")
    gaps = []
    for left, right in zip(active, active[1:]):
        if (right-left-1) * step >= min_gap:
            gaps.append(((left+1)*step, right*step))
    return active[0]*step, (active[-1]+1)*step, gaps


def fit_regions(lines, levels, step, duration, threshold=-40.0,
                min_gap=0.18, leading=0.1, trailing=0.15):
    """Choose ordered silence boundaries using script-length and gap costs."""
    if not all(map(math.isfinite, (threshold, min_gap, leading, trailing))):
        raise ValueError("Audio settings must be finite.")
    if threshold >= 0 or min_gap <= 0 or min(leading, trailing) < 0:
        raise ValueError("Use a negative threshold, positive gap, and nonnegative padding.")
    first, last, gaps = detect_gaps(levels, step, threshold, min_gap)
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
    expected = [(last-first)*x/sum(w) for x in w]
    costs = {0: 0.0}
    history = []
    m = len(nodes)
    for k in range(n):
        next_costs, parents = {}, {}
        targets = [m-1] if k == n-1 else range(k+1, m-(n-k-1))
        for j in targets:
            best, parent = math.inf, None
            for i, cost in costs.items():
                if i >= j or nodes[j][0] <= nodes[i][1]:
                    continue
                actual = mids[j]-mids[i]
                length_cost = math.log(max(actual, 0.02)/max(expected[k], 0.02))**2
                gap_bonus = 0.35*math.log1p((nodes[j][1]-nodes[j][0])/min_gap)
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



def _score(lines, regions, levels, step, reference):
    """Compare fits on a common scale, penalizing missed audible frames."""
    # A quiet reference is held constant across candidates.
    # Duration cost uses actual sound spans, not candidate-specific gap units.
    w = weights(lines)
    durations = [max(0.02, r.end-r.start) for r in regions]
    pace = median(d/x for d,x in zip(durations,w))
    mismatch = sum(min(4, math.log(d/max(0.01, pace*x))**2)
                   for d,x in zip(durations,w))/len(w)
    active = [x >= reference for x in levels]
    covered = 0
    for r in regions:
        a = max(0, math.floor(r.start/step))
        b = min(len(levels), math.ceil(r.end/step))
        covered += sum(active[a:b])
    loss = max(0, sum(active)-covered)/max(1,sum(active))
    # Prefer cuts with low levels at the midpoint between adjacent regions.
    cuts = []
    for a,b in zip(regions,regions[1:]):
        mid = (a.end+b.start)/2
        idx = min(len(levels)-1, max(0, round(mid/step)))
        neighborhood = levels[max(0,idx-2):idx+3]
        cuts.append(sum(x >= reference for x in neighborhood)/len(neighborhood))
    return mismatch + 8*loss + (sum(cuts)/max(1,len(cuts)))*0.7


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
    for threshold in thresholds:
        for gap in (0.12,0.20,0.32,0.50,0.80):
            try:
                _,_,gaps = detect_gaps(levels,step,threshold,gap)
            except ValueError:
                continue
            count = len(gaps)
            max_found = max(max_found,count)
            if need <= count <= 400:
                # Favor a modest surplus, but keep diverse threshold options.
                priority = abs(count-need)/max(1,need) + 0.025*abs(threshold-reference)
                configs.append((priority,threshold,gap,count))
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
    for _,threshold,gap,_ in selected:
        try:
            regions,warnings = fit_regions(lines,levels,step,duration,threshold,gap,leading,trailing)
        except ValueError:
            continue
        score = _score(lines,regions,levels,step,reference)
        fits.append((score,threshold,gap,regions,warnings))
    if not fits:
        raise ValueError("Automatic fitting found no valid ordered alignment. Try manual settings.")
    fits.sort(key=lambda f:f[0])
    score,threshold,gap,regions,warnings = fits[0]
    # Similar-scoring candidates indicate boundary uncertainty, not wrong words.
    alternatives = [f[3] for f in fits[1:] if f[0] <= score+0.20]
    reviews = assess(lines,regions,levels,step,threshold,gap,alternatives)
    return Analysis(reviews,threshold,gap,len(fits),tuple(warnings))


