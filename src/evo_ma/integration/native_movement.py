"""Reconcile displayed signed movements at a narrowly defined change of state."""
def check_changes(ops, visible, entry, state, units):
    # Recognize target - opening followed by a direct reset to target +/- another amount.
    # A demand deficit is also a difference, but stock - demand is not a reset to demand.
    written=set()
    for i,(delta,op,target,field) in enumerate(ops):
        if (op=="sub" and delta in visible and field in visible and field in entry
                and field not in written and target in written and target!=delta and delta!=field):
            subsequent=ops[i+1:]
            updates=[(fn,x,y) for name,fn,x,y in subsequent if name==field]
            if (len(updates)==1 and not any(n in {target,delta} for n,_,_,_ in subsequent)
                    and units[delta]==units[field]):
                fn,x,y=updates[0]
                reset=(fn in {"sub","add"} and x==target) or (fn=="add" and y==target)
                if reset and state[field]-entry[field]!=state[delta]:
                    raise ValueError(f"Unreconciled movement {delta}: {field} does not change by this amount. "
                                     "Use final minus opening, settle charges against their actual source, "
                                     "or label gross and net separately and calculate movement on final balances.")
        written.add(delta)
