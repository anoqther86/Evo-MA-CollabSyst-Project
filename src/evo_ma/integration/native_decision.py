"""Cross-case facts derived from executed quantities, before any interpretation is written."""
from decimal import Decimal
from itertools import combinations
import re


def compare(execution, links):
    """Compare identical demand and rate schedules. Never treat 'none' as period zero."""
    facts = {}
    pairs = []
    schedules = {}
    for i, (key, path) in enumerate(execution.items()):
        label = chr(65+i)
        hit = links.get(key + ".first_positive", {})
        row = dict(model_key=key, changed=any("movement" in e for e in path),
                   shock=any(e.get("first_decline") for e in path))
        if hit.get("tested"):
            row.update(first_unmet=hit["value"], horizon=len(hit["tested"]))
        fields=("balance",) if hit.get("tested") else ("balance","surplus","change_pct","free_change_pct")
        for field in fields:
            ref = links.get(key+"."+field, {})
            if "node" in ref:
                row[field] = ref["value"]
        moves = [e["first_change"]["percent"] for e in path if e.get("first_change")]
        if len(moves)==1 and moves[0]:
            row["rate_only"] = moves[0]
            change = next(e["first_change"] for e in path if e.get("first_change"))
            if change.get("after_use") and change.get("delta"):
                row["rate_basis"] = dict(delta=change["delta"], denominator=change["after_use"],
                    definition="aggregate change on total remaining after planned use, excluding the use itself")
        targets = [e["target_pct_of_total"] for e in path if e.get("target_pct_of_total")]
        if len(targets)==1:
            row["targets_before_cost"] = targets[0]
            if len(targets[0])>1 and len(set(targets[0].values()))==1:
                row["equal_targets"] = sorted(targets[0])
        transfers = [e for e in path if "movement" in e]
        if len(transfers)==1 and "gross_movement" in transfers[0]:
            row.update(gross_movement=transfers[0]["gross_movement"],movement_unit=transfers[0]["unit"])
        if "free_change_pct" in row:
            row["free_change_basis"] = "signed total change / (opening total minus protected reserve)"
            if path and "reserve_totals" in path[-1]:
                proof=path[-1]["reserve_totals"]
                if (proof["whole"]!=row.get("change_pct") or proof["unreserved"]!=row["free_change_pct"]
                        or proof["closing"]!=row.get("balance")):
                    raise ValueError("Reported changes disagree with independently reconstructed closing amounts.")
                row["reserve_totals"]=proof
        if path and "market_path" in path[-1]:
            row["market_path"]=path[-1]["market_path"]
        facts[label] = row
        schedules[label] = [{k:e.get(k) for k in ("periods","demand","escalation","growth","decline","first_decline")}
                            for e in path if "periods" in e]
    for a,b in combinations(facts,2):
        x,y = facts[a],facts[b]
        if schedules[a]!=schedules[b] or x.get("horizon")!=y.get("horizon"):
            continue
        result = dict(cases=[a,b])
        if "first_unmet" in x and "first_unmet" in y:
            def full(r):
                return r["horizon"] if r["first_unmet"]=="none" else int(r["first_unmet"])-1
            result["fully_met_before_first_gap"] = {a:full(x), b:full(y)}
            result["longer_coverage"] = a if full(x)>full(y) else b if full(y)>full(x) else "equal"
        if "rate_only" in x and "rate_only" in y:
            p,q = [Decimal(r["rate_only"].rstrip("%").replace(",","")) for r in (x,y)]
            result["higher_signed_rate_effect"] = a if p>q else b if q>p else "equal"
        if len(result)>1:
            pairs.append(result)
    return dict(cases=facts, comparisons=pairs)


def reserve_evidence(decision, sources, body):
    """Bind separate requester loss references only when both scopes are unambiguous."""
    cases=decision["cases"]
    if not cases or not all({"surplus","change_pct","free_change_pct"} <= set(c) for c in cases.values()):
        return []
    def amount(text):
        return Decimal(str(text).replace(",","").rstrip("%"))
    def scope(text):
        whole=re.search(r"\b(?:whole|overall|entire|total|aggregate)\b",text)
        part=re.search(r"\b(?:unreserved|unprotected|long.term (?:portion|part|sleeve)|non.reserved|"
                       r"remaining (?:portion|capital)|free portion)\b",text)
        if bool(whole)!=bool(part):
            return "change_pct" if whole else "free_change_pct"
    limits={}
    for key,text in sources.items():
        if not key.startswith("answer"):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+|\n+",text.casefold()):
            if (not re.search(r"\b(?:accept|tolerate|within|tolerance|limit|maximum|up to)\b",sentence)
                    or re.search(r"\b(?:not|cannot|never|minimum|at least|hypothetical|forecast)\b",sentence)):
                continue
            for clause in re.split(r"\b(?:and|but|while|whereas|if)\b|;",sentence):
                numbers=re.findall(r"(?<![\w.+-])(\d+(?:\.\d+)?)\s*%",clause)
                target=scope(clause)
                if (target and len(numbers)==1 and Decimal(numbers[0])<=100
                        and re.search(r"\b(?:loss|decline|fall|drop|decrease)\b",clause)
                        and re.search(r"\b(?:accept|tolerate|within|tolerance|limit|maximum|up to)\b",clause)):
                    limits.setdefault(target,set()).add(Decimal(numbers[0]))
    bound={k:next(iter(v)) for k,v in limits.items() if len(v)==1}
    if len(bound)!=2:
        bound={}
    lines=[]
    for label,c in cases.items():
        c["reserve_checks"]={}
        terms=[]
        for field,description in (("change_pct","whole"),("free_change_pct","unreserved")):
            if field not in bound:
                continue
            loss=-amount(c[field])
            relation="above" if loss>bound[field] else "at" if loss==bound[field] else "below"
            c["reserve_checks"][field]=dict(reference=str(bound[field]),loss_vs_reference=relation)
            terms.append(f"{description} change {c[field]} (loss {relation} {bound[field]}%)")
        if proof:=c.get("reserve_totals"):
            terms.insert(0,f"{proof['unit']} rate effect {proof['rate_delta']} less fees {proof['fees']} "
                         f"gives net change {proof['net']} on {proof['opening']} overall "
                         f"or {proof['unreserved_base']} unreserved")
        if terms:
            lines.append(f"Case {label} — "+", ".join(terms)+".")
    if all(c.get("reserve_totals",{}).get("has_rate_effect") for c in cases.values()):
        for sentence in re.split(r"(?<=[.!?;])\s+|\n+",body.casefold()):
            if (re.search(r"\b(?:whole|overall|reported|unreserved|net|total)\b[^.;]{0,45}"
                          r"\b(?:changes?|loss(?:es)?|declines?)\b[^.;]{0,35}"
                          r"\b(?:is|are|reflects?|represent|measure)\s+(?:only |just |solely )?"
                          r"(?:(?:rebalance|trading|transfer|transaction)[ -])?(?:fees?|costs?)\b",sentence)
                    and not re.search(r"\b(?:plus|including|together|combined|and (?:the )?(?:market|rate|shock))\b",sentence)):
                raise ValueError("Net change includes rate effects and fees. Use the reconciled opening, "
                                 "closing and unreserved bases. Never classify this as fees alone.")
    def clauses():
        for sentence in re.split(r"(?<=[.!?;])\s+|\n+",body.casefold()):
            # Share a leading scope only when the whole sentence has one outcome basis.
            shared=scope(sentence)
            for phrase in re.split(r"\b(?:while|whereas|but)\s+(?=case\s+[a-h]\b)",sentence):
                yield phrase,scope(phrase) or shared
    for part,field in clauses():
        names=[x.upper() for x in re.findall(r"\bcase\s+([a-h])\b",part)]
        if len(names)!=1 or names[0] not in cases or re.search(r"\b(?:no|not|never|neither)\b",part):
            continue
        label=names[0]
        if len(cases)==2:
            other=next(k for k in cases if k!=label)
            for rank in re.finditer(r"\b(larger|higher|smaller|lower|greater|less|more)\s+"
                                    r"(?:post.cost |remaining |residual |net |cash )*(?:surplus|buffer)\b",part):
                if re.search(r"\b(?:than (?:before|initially)|opening|initial)\b",part):
                    continue
                gap=amount(cases[label]["surplus"])-amount(cases[other]["surplus"])
                if not gap or (gap>0)!=(rank[1] in {"greater","more","larger","higher"}):
                    raise ValueError(f"Incorrect buffer ranking. Case {label} surplus {cases[label]['surplus']}, "
                                     f"Case {other} surplus {cases[other]['surplus']}. Recheck every reference.")
        if field in bound:
            check=cases[label]["reserve_checks"][field]
            above=check["loss_vs_reference"]=="above"
            misses=re.search(r"\b(?:exceeds?|breaches?|violates?)\s+(?:(?:its|the|that|this) )?(?:limit|tolerance|reference)\b",part)
            if (misses and not above) or (above and re.search(r"\b(?:stays?|remains?) within\b",part)):
                raise ValueError(f"Wrong threshold for Case {label}. {field} loss is {check['loss_vs_reference']} "
                                 f"its own {bound[field]}% reference. Never transfer a limit across scopes.")
    return lines


def measured_tradeoffs(decision,sources):
    """Surface only matched outcomes with an explicitly scoped percentage threshold."""
    if not decision["comparisons"]:
        return []
    candidates=set()
    for label,source in sources.items():
        if not label.startswith("answer"):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+",source):
            found=re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)\s*%",sentence)
            if (len(found)==1 and re.search(r"(?i)\b(?:loss|decline|drop|drawdown|fall)\b",sentence)
                    and re.search(r"(?i)\b(?:markets?|market movements?)\b",sentence)
                    and re.search(r"(?i)\b(?:accept\w*|toleran\w*|limit|maximum|up to)\b",sentence)
                    and re.search(r"(?i)\b(?:separate|exclud\w*)\b",sentence)
                    and not re.search(r"(?i)\b(?:component|minimum|at least|not agreed|do not accept)\b",sentence)):
                candidates.add(found[0])
    if len(candidates)!=1:
        return []
    bound=candidates.pop()
    from .native_policy import needs_path, path_summary
    if needs_path(sources):
        return path_summary(decision,bound)
    lines=[]
    for pair in decision["comparisons"]:
        if "higher_signed_rate_effect" not in pair or "longer_coverage" not in pair:
            continue
        a,b=pair["cases"]
        def phrase(key):
            impact=decision["cases"][key]["rate_only"]
            loss=-Decimal(impact.replace(",","").rstrip("%"))
            relation="above" if loss>Decimal(bound) else "below" if loss<Decimal(bound) else "at"
            return f"Case {key} ({impact}) has a loss magnitude {relation}"
        rank=pair["longer_coverage"]
        coverage="equal coverage" if rank=="equal" else f"longer coverage in Case {rank}"
        lines.append(f"After scheduled use, the shock affects the remaining total. "
                     f"Against the stated {bound}% market-loss reference, {phrase(a)} it and {phrase(b)} it, "
                     f"excluding planned use. The matched schedules show {coverage}.")
    return lines


def timing_claims(body,decision):
    """Check only unambiguous references to an executed post-consumption event."""
    observed=[k for k,v in decision["cases"].items() if v.get("shock")]
    if not observed or any("rate_only" not in decision["cases"][k] for k in observed):
        return
    loss=r"\b(?:loss|decline|shock|drop|fall|reduction|decrease|rate change)\b"
    use=r"\b(?:withdrawals?|draws?|payouts?|demands?|consumption|spending|disbursements?|planned use)\b"
    sequence=(loss+r"[^,:]{0,50}\b(?:before|prior to|precedes?)\b[^,:]{0,55}"+use+
              "|"+use+r"[^,:]{0,45}\b(?:after|following|follows?)\b[^,:]{0,40}"+loss)
    for clause in re.split(r"[.!?;\n]+(?:\s+|$)|,\s+(?:but|yet)\s+",body,flags=re.I):
        for match in re.finditer(sequence,clause,re.I):
            # A later qualification of a different verb must not neutralize this assertion.
            prefix=clause[:match.start()].rsplit(",",1)[-1]
            if re.search(r"\b(?:if|hypothetical|instead of|rather than|would have)\b",prefix,re.I):
                continue
            if re.search(r"\b(?:not|never|no|instead of|rather than|would have)\b",
                         prefix[-18:]+match[0],re.I):
                continue
            raise ValueError("Wrong order of events in prose. The measured shock occurs AFTER planned use. "
                             "Take demand at the beginning, then measure rate-only effects on the remainder. "
                             "Correct all assumptions, results and advice.")


def allocation_claims(body, cases):
    """Check explicit rankings and direct attributions against displayed measurements."""
    if not cases or not all("free_change_pct" in case for case in cases.values()):
        return
    gross = {(c.get("movement_unit"),c.get("gross_movement")) for c in cases.values()}
    tied = len(cases)>1 and len(gross)==1 and all(next(iter(gross)))
    for clause in re.split(r"(?<=[!?;])\s+|(?<!\d)\.\s+|\n+",body.casefold()):
        if (tied and re.search(r"\b(?:smaller|larger|lower|greater|higher|less|more)\s+"
                r"(?:(?:total|gross|overall)\s+)?(?:rebalance|rebalancing|turnover|trading volume|"
                r"amount (?:traded|moved|transferred))\b",clause)
                and not re.search(r"\b(?:no|neither|not|isn't|isn’t)\b",clause)):
            raise ValueError("The displayed gross movements tie. Do not rank the size of the total "
                             "transfer, including conditional advice. Distinguish changes in individual pools.")
        match = re.search(r"\b(?:unreserved|unprotected|non.reserved|long.term)\s+"
                          r"(?:(?:portion|sleeve|part|balance|capital|pool)(?:['’]s)?\s+)?"
                          r"(?:loss|decline|change|fall)\s+(?:is|was|equals|of)\s+(?:the\s+)?"
                          r"([-+−]?\d+(?:\.\d+)?)\s*%",clause)
        if not match or re.search(r"\b(?:limit|tolerance|hypothetical|permitted|maximum|up to)\b",clause[:match.start()]):
            continue
        named = re.findall(r"\bcase\s+([a-h])\b",clause)
        options = [cases[named[0].upper()]] if len(named)==1 and named[0].upper() in cases else cases.values()
        amount = Decimal(match[1].replace("−","-"))
        digits = max(0,-amount.as_tuple().exponent)
        if all(abs(abs(Decimal(str(c["free_change_pct"]).replace(",","").rstrip("%")))-abs(amount))
               > Decimal("0.5").scaleb(-digits) for c in options):
            raise ValueError("The reported unreserved change must match free_change_pct. "
                             "Do not substitute a component shock or a preference threshold.")


def basis_claims(body, decision):
    """Reject direct denials of executed metrics. Do not infer a metric from a pool name."""
    cases = decision["cases"]
    if cases and all("free_change_pct" in r for r in cases.values()) and re.search(
            r"(?i)\b(?:reported rate.only result|rate.only change|aggregate loss)\b[^.;]{0,55}"
            r"(?:after (?:planned )?use|post.use|after withdrawals?)\b",body):
        raise ValueError("This reserve calculation has no planned use event. Compare total and unreserved changes.")
    shocks = [v for v in cases.values() if v.get("shock")]
    aggregate = shocks and all(v.get("rate_only") and v.get("rate_basis") for v in shocks)
    separate = cases and all(v.get("free_change_pct") and v.get("surplus") for v in cases.values())
    for sentence in re.split(r"(?<=[.!?])\s+|\n+",body.casefold()):
        labels = re.findall(r"\bcase\s+([a-h])\b",sentence)
        case = cases.get(labels[0].upper(), {}) if len(labels)==1 else {}
        if case.get("equal_targets"):
            for part in sentence.split(";"):
                if re.search(r"\b(?:if|before|initial|opening|after (?:growth|stress)|untargeted)\b",part):
                    continue
                match = re.search(r"\b(\w+) (?:remains|is) the (?:larger|smaller) "
                                  r"(?:\w+ ){0,2}(?:concentration|allocation|weight|target)\b",part)
                if match and any(match[1]==k or (len(k)>=4 and match[1].startswith(k))
                                 for k in case["equal_targets"]):
                    raise ValueError("Tied target weights for "+str(case["equal_targets"])+". State the tie. "
                                     "If ranking a different exposure, identify the basis explicitly.")
    for clause in re.split(r"(?<=[.!?;])\s+|\n+",body.casefold()):
        if re.search(r"\b(?:if|hypothetical|would|could|might|unless|not only)\b",clause):
            continue
        if aggregate and re.search(
                r"\b(?:reported|measured|shown|computed|market.only|rate.only|loss measure|this rate|this effect)"
                r"[^.;]{0,40}\b(?:not|isn't|isn’t)\s+(?:an? |the )?"
                r"(?:aggregate post[- ](?:use|withdrawal)|post[- ](?:use|withdrawal) aggregate)"
                r"\s+(?:loss|change|effect|rate|decline)\b",clause):
            raise ValueError("Wrong denominator. The reported rate-only change IS the aggregate change "
                             "on the remaining total after planned use. Only the input shock is component-specific. "
                             "Remove contrary claims everywhere, including limitations.")
        if (separate and re.search(r"\b(?:long.term|unreserved|unprotected|non.reserved|free portion)\b"
                                  r"[^.;]{0,48}\b(?:loss|decline|change|fall)\b",clause)
                and re.search(r"\b(?:not|never) (?:separately |explicitly )?(?:computed|calculated|measured)\b",clause)
                and not re.search(r"\b(?:actual|future|realized|peak.to.trough|annualized|net.of)\b",clause)):
            raise ValueError("A separate simulated change IS computed as free_change_pct, on total less "
                             "the reserve. Compare that result to any matching limit. Do not claim it is unknown.")
        labels = re.findall(r"\bcase\s+([a-h])\b",clause)
        if len(labels)!=1:
            continue
        case = cases.get(labels[0].upper(), {})
        if "first_unmet" in case:
            funded = case["first_unmet"]=="none"
            yes = re.search(r"\bcase [a-h] (?:fully )?(?:funds|covers|meets) "
                            r"(?:the (?:full )?schedule|all (?:scheduled )?(?:draws|payments|withdrawals))\b",clause)
            no = re.search(r"\bcase [a-h] (?:has (?:a |an )?(?:funding )?(?:gap|shortfall)|"
                           r"fails to (?:fund|meet|cover) the full schedule)\b",clause)
            if (yes and not funded) or (no and funded):
                raise ValueError(f"Case {labels[0].upper()} has first unmet period {case['first_unmet']}. "
                                 "Correct the schedule coverage claim, including any final-period gap.")



def check(body, decision):
    """Reject explicit reversals. Leave ambiguous references to independent contextual review."""
    timing_claims(body,decision)
    basis_claims(body,decision)
    allocation_claims(body,decision["cases"])
    for sentence in re.split(r"(?<=[.!?])\s+|\n+",body):
        if not sentence or re.search(r"\b(no|never|not|neither|doesn't|wouldn't)\b",sentence,re.I):
            continue
        labels = re.findall(r"\bcase\s+([a-h])\b",sentence,re.I)
        labels = [x.upper() for x in labels]
        for rel in decision["comparisons"]:
            winner = rel.get("longer_coverage")
            ids = rel["cases"]
            if (len(labels)==2 and set(labels)==set(ids) and rel.get("higher_signed_rate_effect")
                    and all(Decimal(decision["cases"][i]["rate_only"].replace(",","").rstrip("%"))<0 for i in ids)):
                match = re.search(r"\bcase [a-h] (?:has|suffers|shows|incurs) (?:a |the )?"
                                  r"(smaller|larger|lower|higher) (?:market.only|rate.only|aggregate post.use) "
                                  r"(?:loss|decline|drop) than case [a-h]\b", sentence, re.I)
                if match:
                    better = labels[0] if match[1].lower() in {"lower","smaller"} else labels[1]
                    if better != rel["higher_signed_rate_effect"]:
                        raise ValueError("Reversed loss ranking. A less negative rate-only change means "
                                         "a smaller loss. Compare on the after-use balance.")
            if not winner:
                continue
            if len(labels)==2 and set(labels)==set(ids):
                middle = re.split(r"\bcase\s+[a-h]\b",sentence,flags=re.I)[1]
                earlier = re.search(r"\b(?:depletes?|fails?|runs? out|falls? short|exhausts?|gap|shortfall)\b.{0,34}\b(earlier|sooner|later)\b",middle,re.I)
                longer = re.search(r"\b(?:lasts?|survives?|sustains?|covers?|funds?)\b.{0,30}\b(longer|shorter|fewer|more)\b",middle,re.I)
                match = earlier or longer
                if not match:
                    continue
                implied = labels[0] if match[1].lower() in {"later","longer","more"} else labels[1]
            elif not labels:
                # Implicit policy names are usable only with a unique matched pair.
                change = re.search(r"\b(shortens?|reduces?|extends?|lengthens?|improves?)\s+(?:the\s+)?(stress|adverse|base|baseline)[ -](?:case |scenario )?(?:sustainability|coverage|longevity|duration)\b",sentence,re.I)
                if not change or not re.search(r"(?i)\b(?:current|unchanged|existing|original)\b",sentence):
                    continue
                stress = change[2].lower() in {"stress","adverse"}
                choices = [pair for pair in decision["comparisons"] if "longer_coverage" in pair
                           and all(decision["cases"][i]["shock"]==stress for i in pair["cases"])
                           and len({decision["cases"][i]["changed"] for i in pair["cases"]})==2]
                if choices!=[rel]:
                    continue
                action = re.search(r"(?i)\b(?:proposed|adjusted|new|alternative|revised)\b",sentence[:change.start()])
                old = re.search(r"(?i)\b(?:current|unchanged|existing|original)\b",sentence[change.end():])
                if not action or not old:
                    continue
                increases = change[1].lower().startswith(("extend","lengthen","improve"))
                implied = next(i for i in ids if decision["cases"][i]["changed"]==increases)
            else:
                continue
            if implied!=winner:
                raise ValueError("Reversed coverage comparison. Fully funded periods before first gap: "
                                 +str(rel["fully_met_before_first_gap"])+". Correct the analysis AND every "
                                 "recommendation. Distinguish the two environments and rate-only risk.")


GUIDE = """Use decision_facts to bind every comparison and recommendation to the actual table
letters. Compare alternatives under MATCHED conditions only. More fully met periods means longer
coverage. A higher signed rate means less loss if negative. Check each independently. State explicitly
which case is preferred under which criterion, including the cost of that choice in the other
environment. Do not reverse the comparison in a later paragraph. If approximate tolerances are
marginally missed, state the excess and make any recommendation conditional on confirmation.
In every explanation be explicit about what is known at the START, its largest concentration
or dependency if requested, and the limits of any diversification argument. Each first shock with a
rate_only result is applied AFTER planned use. Never reverse this sequence in an assumption.
A rebalance sets a new share of TOTAL before fees. Name the target pool and destination weight,
not the fraction sold. In particular a destination of X% does not mean X% of that pool was sold.
Do not assume composition, overlap, currency protection or other unavailable attributes.
Never extrapolate from just the name of a category. Mark every extra assumption explicitly.
Treat rate_basis and free_change_basis as definitions. A computed aggregate loss can coexist with
unknown future risk. Compare each computed measure against its OWN threshold, including unreserved
capital if protected funds are set aside. Separate starting shares from equal targets and later balances.
When a schedule fails, explain how the path of demand and the changing balance lead to the gap."""
