"""Evidence actually opened for a submission, indexed by its immutable artifact version."""
import hashlib
import re
from collections import deque


def key(ref):
    return f"{ref['artifact_id']}@{ref['version']}"


def attach(store, outputs, inputs, receipt=None):
    commissioned = {r["artifact_id"] for r in outputs}
    dependencies = [r for r in inputs if r["artifact_id"] not in commissioned]
    current_ids = {r["artifact_id"] for r in dependencies}
    inherited_receipts = []
    for old in inputs:
        if old["artifact_id"] in commissioned:
            previous = store.get(key(old), {})
            dependencies.extend(r for r in previous.get("inputs", ()) if r["artifact_id"] not in current_ids)
            inherited_receipts.extend(previous.get("public", ()))
    for ref in outputs:
        # An author may supply new grounding for otherwise unchanged text.
        record = store.setdefault(key(ref), {"inputs":[], "public":[]})
        for source in dependencies:
            if source not in record["inputs"]:
                record["inputs"].append(source)
        for source in [*inherited_receipts, receipt]:
            if source and source not in record["public"]:
                record["public"].append(source)


def lineage(store, roots):
    """Walk only authorized handoff edges. Never search other members' workspaces."""
    direct = {key(r) for r in roots}
    seen, files, receipts = set(), {}, {}
    pending = deque(roots)
    while pending:
        ref = pending.popleft()
        ident = key(ref)
        if ident in seen:
            continue
        seen.add(ident)
        if ident not in direct:
            files[ident] = ref
        record = store.get(ident, {})
        for receipt in record.get("public", ()):
            source = receipt["file"]
            receipts[key(source)] = receipt
            if key(source) not in seen:
                pending.append(source)
            pending.extend(receipt.get("passages", ()))
        pending.extend(record.get("inputs", ()))
    return list(files.values()), list(receipts.values())


def verify_opened(required, opened, actor):
    actual = {(key(r), r["sha256"]) for r in opened if r.get("opened_by") == actor}
    missing = [r for r in required if (key(r), r["sha256"]) not in actual]
    if missing:
        labels = ", ".join(f"{r['name']} v{r['version']}" for r in missing)
        raise ValueError(f"The reviewer has not opened the required pinned files: {labels}")


def target_receipts(store, targets, supplementary, receipts):
    """A successful unrelated lookup for a second product cannot clear the first."""
    attached = {key(r["file"]):{**r, "targets":[]} for r in receipts}
    for target in targets:
        _, sources = lineage(store, [target, *supplementary])
        for source in sources:
            attached[key(source["file"])]["targets"].append(target["sha256"])
    return list(attached.values())


def record_lookup(space, order, outputs, render):
    observations = [o for o in order["observations"] if o["tool"] in {"search.query", "search.fetch"}]
    if not observations and order.get("public_evidence_order") != order["id"]:
        return None
    fetches = [o["result"] for o in observations if o["tool"] == "search.fetch"]
    verified = [r for r in fetches if r.get("ok") and r.get("body_fetched") and r.get("url")
                and isinstance(r.get("text"), str) and r["text"].strip()]
    passages = []
    def archive_omitted(result, start, text):
        for pos in range(0, len(text), 24 * 1024):
            chunk = text[pos:pos+24 * 1024]
            header = (f"Opened public source: {result['url']}\nRetrieved: {result.get('retrieved_at') or 'unrecorded'}\n"
                      f"Fetched text range [{start+pos}, {start+pos+len(chunk)}).\n\n")
            part = header + chunk
            ref = space.source_receipt(hashlib.sha256(part.encode()).hexdigest(), part)
            if ref not in passages:
                passages.append(ref)
    body = render(order, on_omitted=archive_omitted)
    digest = hashlib.sha256(body.encode()).hexdigest()
    # A runtime-created lookup helper already publishes these exact host-verified bytes.
    file = next((r for r in outputs if order.get("lookup_for") and r["sha256"] == digest), None)
    if file is None:
        file = space.source_receipt(digest, body)
    return {"file":file, "passages":passages, "queries":len(observations) - len(fetches), "fetches":len(fetches),
            "opened_pages":len({r["url"] for r in verified})}


def manifests(session, space, render):
    if "evidence_lineage" in session:
        return session["evidence_lineage"]
    store = session["evidence_lineage"] = {}
    # Resume pre-lineage sessions only from recorded opens paired with a submit
    # and a uniquely identifiable archive object. Today's order graph may differ.
    known = {}
    for run in session["runs"]:
        for ref in [*run.get("materials", ()), *run.get("prior", ())]:
            known.setdefault(ref["sha256"], {})[key(ref)] = ref
        actions = {}
        orders = {o["id"]:o for o in run.get("orders", ())}
        for event in run.get("events", ()):
            if event["event"] == "member_action":
                actions[event["order"]] = event
            if event["event"] != "author_submitted":
                continue
            outputs = event["files"]
            author = actions.get(event["order"], {})
            exact = [next(iter(known[h].values())) for h in author.get("opened", ()) if len(known.get(h, {})) == 1]
            order = orders.get(event["order"])
            receipt = (record_lookup(space, order, outputs, render)
                       if order and order.get("files") == outputs and order.get("actor_id") == event.get("actor")
                       else None)
            attach(store, outputs, exact, receipt)
            for ref in outputs:
                known.setdefault(ref["sha256"], {})[key(ref)] = ref
    return store


def packet(receipts):
    return {"receipts":[{**{k:v for k,v in r.items() if k not in {"file","passages"}},
                         "additional_passages":[{"name":p["name"],"sha256":p["sha256"]} for p in r.get("passages", ())],
                         **{k:r["file"][k] for k in ("name","version","sha256")}} for r in receipts],
            "use":"Public verification comes from the identified host-recorded page passages. Search listings, "
                  "failed fetches, dates of lookup and a teammate's unsupported assertion do not verify the "
                  "claim. Check the relevant passage, source date and attribution for each material external "
                  "fact. Distinguish facts supplied by the requester, calculations, assumptions and forecasts. "
                  "If no page supports a material claim, remove or qualify the claim in each affected customer "
                  "file or obtain a relevant source. An honest evidence limitation is acceptable when the "
                  "requested product remains usable. Vote only on the commissioned review targets."}


# Measured or dated numeric assertions survive in attractive-looking drafts even
# when a collector retrieved only titles. Leave predictions, assumptions, client
# parameters and ordinary calculations to the independent reader.
_NUMBER = re.compile(r"\b\d+(?:[.,]\d+)*(?:%|\b)")
_OBSERVED = re.compile(r"\b(?:currently|latest|as of|at present|year.to.date|stood at|was measured at|"
                       r"was recorded at|is trading at|reported|recorded|measured|closed at|trades at|"
                       r"reached|rose to|fell to)\b", re.I)
_QUALIFIED = re.compile(r"\b(?:assum(?:e[ds]?|ing|ption)|hypothetical|illustrative|unverified|"
                        r"unable to verify|could not (?:confirm|verify)|not verified|forecast|projected|"
                        r"scenario|for example|suppose|target(?:s|ed)?|if)\b", re.I)


def unsupported_measurement(text, given):
    """Return a specific observed claim for a failed public lookup, if ungrounded."""
    grounded = [" ".join(t.casefold().split()) for t in given if t]
    for line in re.split(r"(?:[.!?](?=\s|$)|[;\n]|</(?:p|li|td|tr|h[1-6])>)", text, flags=re.I):
        visible = re.sub(r"<[^>]+>", " ", line)
        visible = " ".join(visible.strip(" #-*|").split())
        if (_NUMBER.search(visible) and _OBSERVED.search(visible) and not _QUALIFIED.search(visible)
                and not any(visible.casefold() in source for source in grounded)):
            return visible
    return ""
