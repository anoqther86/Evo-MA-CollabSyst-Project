"""Checks on executed choices and flow-adjusted losses, independent of report titles."""
from decimal import Decimal, localcontext
from itertools import combinations
import re


def allocation_count(task):
    """Only bind an explicit count of alternative allocations of a split resource."""
    numbers="one two three four five six seven eight".split()
    count=re.search(r"\b([1-8]|"+"|".join(numbers)+r")\s+(?:distinct\s+|different\s+)?"
                    r"(?:alternative|proposed|new)\s+(?:resource\s+|asset\s+|target\s+)?"
                    r"(?:allocations?|splits?|mixes|distributions?)\b",task,re.I)
    if not count:
        return 0
    # Require independent evidence of a partition in one statement. Exclude zero rates.
    for sentence in re.split(r"(?<=[.!?])\s+|\n+",task):
        shares=[Decimal(x) for x in re.findall(r"(?<![\w.%-])(\d{1,3}(?:\.\d+)?)\s*%",sentence)
                if 0<Decimal(x)<100]
        if 2<=len(shares)<=8 and any(sum(group)==100 for n in range(2,min(5,len(shares))+1)
                                      for group in combinations(shares,n)):
            word=count[1].lower()
            return int(word) if word.isdigit() else numbers.index(word)+1
    return 0


def verify_choices(sources, execution):
    """Environment changes, aliases and a second title cannot create an allocation."""
    count=allocation_count(sources["task"])
    if not count:
        return
    if not execution:
        raise ValueError("A split resource with commissioned alternatives needs a resource ledger. "
                         "Declare original shares and actual transfers or targets for each alternative.")
    policies=set()
    for path in execution.values():
        signature=[]
        elapsed=0
        for event in path:
            if "movement" in event:
                active=tuple(sorted((k,x) for k,x in event["movement"].items()
                                    if Decimal(x.replace(",",""))))
                if active:
                    signature.append((elapsed,active))
            else:
                elapsed+=event.get("periods",0)
        if signature:
            policies.add(tuple(signature))
    if len(policies)<count:
        raise ValueError(f"Only {len(policies)} distinct active transfer schedules for {count} "
                         "required alternatives. Opening holdings are shown automatically. "
                         "Supply different non-buffer targets with new_shares for each choice. "
                         "Use one common external condition, leaving enough to meet any reserve after costs.")


class MarketPath:
    """Chain rate-only factors on capital still exposed at each observation boundary."""

    def __init__(self):
        self.index=self.peak=Decimal(1)
        self.drop=Decimal(0)
        self.period=self.peak_at=self.high=self.low=0
        self.exposed=0

    def observe(self, before, after):
        self.period+=1
        if before<=0:
            return
        self.exposed+=1
        with localcontext() as ctx:
            ctx.prec=60
            ratio=after/before
            self.index*=Decimal(ratio.numerator)/Decimal(ratio.denominator)
            if self.index>=self.peak:
                self.peak,self.peak_at=self.index,self.period
            decline=(self.peak-self.index)/self.peak
            if decline>self.drop:
                self.drop,self.high,self.low=decline,self.peak_at,self.period

    def evidence(self):
        if not self.exposed:
            return None
        return dict(peak=self.high,trough=self.low,observations=self.period,
                    exposed=self.exposed,loss_pct=str(100*self.drop),
                    basis="Chain closing total / total after demand and fees for each funded interval. "
                          "Peak-to-trough of that index from inception. Skip zero exposure. "
                          "Period endpoints only, excluding planned flows and transfer charges.")


def needs_path(sources):
    return any(re.search(r"(?i)\b(?:draw[ -]?down|peak[ -]to[ -]trough)\b",v)
               for k,v in sources.items() if k.startswith("answer"))


def path_summary(decision,bound):
    """A limit on cumulative loss cannot be compared to just the first shock."""
    results=[]
    for name,row in decision["cases"].items():
        if not row.get("shock"):
            continue
        path=row.get("market_path")
        if not path:
            return []
        loss=Decimal(path["loss_pct"])
        limit=Decimal(bound)
        shown=format(loss,".2f")
        if Decimal(shown)==limit and loss!=limit:
            relation="near"
        elif loss==limit:
            relation="at"
        else:
            relation="above" if loss>limit else "below"
        results.append(f"Case {name}: {shown}% ({relation} {bound}%)")
    if not results:
        return []
    return ["Simulated market-only peak-to-trough loss at period ends, from inception: "
            +", ".join(results)+". The index compounds each closing balance divided by the "
            "balance after planned use and fees, skipping empty periods. It cannot measure "
            "within-period lows."]


def apply_corrections(text, edits):
    """All anchors must be unique and non-overlapping in the original body."""
    ranges=[]
    for old,new in edits.items():
        if not old.strip() or old==new or text.count(old)!=1:
            return None
        i=text.index(old)
        ranges.append((i,i+len(old),new))
    end=len(text)
    for start,stop,new in sorted(ranges,reverse=True):
        if stop>end:
            return None
        text=text[:start]+new+text[stop:]
        end=start
    return text if ranges and text.strip() else None
