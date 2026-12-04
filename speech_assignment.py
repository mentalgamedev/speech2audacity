"""Conservative transcript-to-script matching, independent of recording order.

A suggestion is a text-similarity heuristic, never a confidence probability.
The entire session sheet is considered, including already approved lines.
"""
from __future__ import annotations

from collections import defaultdict, Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache

from recognition import normalize
from project import UNASSIGNED


@dataclass(frozen=True)
class Candidate:
    index: int
    score: float


@dataclass(frozen=True)
class AssignmentFinding:
    index: int
    transcript: str
    current: int
    candidates: tuple[Candidate,...]
    status: str
    proposed: int|None=None


def ratio(a,b):
    return SequenceMatcher(None,a,b,autojunk=False).ratio()


def bound(a,b,na,nb):
    # Multiset intersection bounds any ordered matching subsequence.
    return 2*sum(min(n,b.get(k,0)) for k,n in a.items())/max(1,na+nb)


class ScriptMatcher:
    def __init__(self,lines):
        self.lines=tuple(lines)
        self.normalized=tuple(normalize(l.text) for l in self.lines)
        self.exact=defaultdict(list)
        self.features=[]
        for i,s in enumerate(self.normalized):
            if s:self.exact[s].append(i)
            words=s.split()
            self.features.append((words,Counter(words),Counter(s)))
        # Bound cache size for long sessions; instance owns cache (no global script retention).
        self.rank=lru_cache(maxsize=2048)(self._rank)

    def _rank(self,heard):
        if not heard:return ()
        words=heard.split()
        wc,cc=Counter(words),Counter(heard)
        exact=self.exact.get(heard,())
        if len(exact)>1:
            return tuple(Candidate(i,1.) for i in exact[:3])
        top=[]
        for i in exact:
            top.append(Candidate(i,1.))
        # Keep the actual top three candidates, not an arbitrary lexical shortlist.
        # Cheap upper bounds skip expensive comparisons only when they cannot improve it.
        for i,s in enumerate(self.normalized):
            if not s or s==heard:continue
            sw,swc,scc=self.features[i]
            upper=.65*bound(wc,swc,len(words),len(sw))+.35*bound(cc,scc,len(heard),len(s))
            if len(top)>=3 and upper+1e-12<top[-1].score:continue
            score=.65*ratio(sw,words)+.35*ratio(s,heard)
            if score<=0:continue
            top.append(Candidate(i,score))
            top.sort(key=lambda c:(-c.score,c.index))
            del top[3:]
        return tuple(top)

    def findings(self,snapshot,transcripts):
        result=[]
        for i,heard in sorted(transcripts.items()):
            if type(i) is not int or not 0<=i<len(snapshot.slots) or not isinstance(heard,str):
                raise ValueError("Invalid transcript evidence.")
            current=snapshot.assignments[i]
            if snapshot.states[i] in ("Approved","Missing"):
                result.append(AssignmentFinding(i,heard,current,(),"Protected review state"))
                continue
            text=normalize(heard)
            candidates=self.rank(text)
            if not text:
                status="No transcript"
                proposed=None
            elif not candidates:
                status="No close match"
                proposed=None
            else:
                first=candidates[0]
                runner=candidates[1].score if len(candidates)>1 else 0.
                # Short utterances must match exactly; near-identical lines require review.
                exact=first.score==1.
                clear=(first.score>=.88 and first.score-runner>=.16
                       and (exact or len(text.split())>=3))
                proposed=None
                if first.score-runner<.16 and first.score>=.72:
                    status="Ambiguous"
                elif not clear:
                    status="Check manually" if first.score>=.60 else "No close match"
                elif first.index==current:
                    status="Current assignment matches"
                else:
                    status="Suggested assignment"
                    proposed=first.index
            result.append(AssignmentFinding(i,heard,current,candidates,status,proposed))
        return tuple(result)


def apply_suggestions(snapshot,lines,transcripts,indices,matcher=None):
    """Apply only still-valid clear proposals; never alter approvals or boundaries."""
    matcher=matcher or ScriptMatcher(lines)
    if matcher.lines!=tuple(lines):raise ValueError("Script changed.")
    findings={f.index:f for f in matcher.findings(snapshot,transcripts)}
    indices=tuple(indices)
    if len(set(indices))!=len(indices):raise ValueError("Duplicate selected region.")
    for i in indices:
        if i not in findings or findings[i].proposed is None:
            raise ValueError("One or more selected suggestions are no longer applicable.")
    updated=snapshot
    for i in indices:
        updated=updated.assign(i,findings[i].proposed,len(lines))
    return updated


def projected_coverage(snapshot,lines,findings):
    """Preview script coverage if all clear proposals are accepted. Not a recording audit."""
    assignments=list(snapshot.assignments)
    for f in findings:
        if f.proposed is not None:assignments[f.index]=f.proposed
    counts=Counter(a for a,s in zip(assignments,snapshot.states) if a!=UNASSIGNED and s!="Missing")
    return (tuple(i for i in range(len(lines)) if not counts[i]),
            tuple(i for i in range(len(lines)) if counts[i]>1))
