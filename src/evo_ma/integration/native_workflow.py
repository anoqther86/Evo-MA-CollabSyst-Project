"""Verify a requested software extension against the previously delivered user's application."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import native_data_interface as data, workflow_surface


GUIDANCE = ("This application must use records produced by the earlier application. Open its real public "
    "entry point and the exact new product. Use the former to create and then modify a record, checking "
    "the latter on the same store after each operation. Verify the requested customer-visible change, "
    "including history when requested. A hand-written fixture or a separate test script cannot establish "
    "this integration. Grant the independent inspector code.run when available. Do not require a CLI for "
    "a browser deliverable. For a generator choose read_surface=generated_html, the produced filename in read_path, "
    "and the label/count actually displayed in its HTML. For a local HTTP interface use read_surface=local_http, "
    "its server arguments with {port} and {store}, and read_path such as /?start=2027-04-18&end=2027-04-18. "
    "A page label such as 'Cancellations (overall): 0' is a valid observed count. Inspect user-visible content. "
    "If the source returns a generated ID, use {created_id} in change_args or the change HTTP path/body; "
    "the runner binds it to the source's successful creation reply. For reserved time, choose a normal "
    "booking with explicit start and end clock times. The runner repeats "
    "that booking after cancellation and checks the manager's net occupied duration on all three real reads.")
REFERENCE = re.compile(r"\b(?:extend|integrate|augment|build on|connect to|previous|prior|existing|earlier|"
                       r"(?:system|application|app|service|tool)['’]s)\b", re.I)
PRODUCT = re.compile(r"(?:^|[/_.-])(?:tests?|check|probe|fixtures?|demo|example)(?:[/_.-]|$)", re.I)
HISTORY = re.compile(r"\b(cancel|refund|withdraw|return|revoke|delet|remov|revers|deactivat)\w*",re.I)


def required(goal, updates=()):
    text=" ".join([goal,*updates])
    if not REFERENCE.search(text) or not data.APP.search(text) or (data.STATIC_TASK.search(text) and not data.BUILD_APP.search(text)):
        return False
    for instruction in reversed([goal,*updates]):
        if data.DEMO_ONLY.search(instruction) or re.search(r"\b(?:waive|skip|omit|drop|no longer (?:need|require))\b"
                r"[^.;!?]{0,30}\b(?:previous|prior|cross.task|external data|integration check)\b",instruction,re.I):
            return False
        if data.DATA.search(instruction) and (data.SOURCE.search(instruction) or data.DIRECT_INPUT.search(instruction)
                or re.search(r"\b(?:records?|data|output|transactions?|logs?)\s+(?:from|of|produced by|written by)\b",instruction,re.I)):
            return True
    return False


def product(name, body=""):
    if not data.product(name):
        return False
    if not PRODUCT.search(name):
        return not re.search(r"(?m)^\s*(?:class\s+\w+\(unittest.TestCase\)|def test_\w+\()",body)
    if not body:
        return False
    # A user's actual application may be called test_results.py or sample_analyzer.py.
    # Distinguish reading real data from a test/demo harness for another application.
    return bool(data.INGRESS.search(body)) and not re.search(
        r"(?m)^\s*(?:from (?:pytest|unittest)\b|import (?:pytest|unittest)\b|"
        r"assert\s+|def test_\w+\()|\bsubprocess\.(?:run|Popen)\(",body)


def runtime_file(name):
    return data.product(name) or (not PRODUCT.search(name) and Path(name).suffix.lower() in
                              {".json",".toml",".yaml",".yml",".sql",".css"})


def packages(run, order, target_orders, workspace, targets):
    """Re-use earlier signed products or only unsigned products granted on this dependency chain."""
    selected={r["name"] for o in (order,*target_orders) for r in o.get("internal_support",[])}
    signed=run.get("prior",[])
    earlier=signed or [r for r in (run.get("unsigned_inputs") or {}).get("files",[]) if r["name"] in selected]
    earlier=[r for r in earlier if runtime_file(r["name"])]
    current=[r for r in workspace.values() if runtime_file(r["name"]) and r["name"] in run["deliverables"]
             and (r not in earlier or r in targets)]
    origin="signed previous task" if signed else "authorized unsigned previous task"
    return ([{**r,"workflow_origin":origin} for r in earlier],current)


class Mutation(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    method: str = Field(description="Actual writer's POST, PUT, PATCH or DELETE method.")
    path: str = Field(max_length=500,description="Origin-relative operation path, optionally containing {record}.")
    body: dict[str,str|int|float|bool|None] | None = Field(default=None,description="Flat JSON body from the public interface.")


class GroupMetric(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    entity: str = Field(min_length=1, max_length=100, description="Exact category value sent to the producer, e.g. West Depot.")
    label: str = Field(min_length=1, max_length=90, description="Visible numeric column header for that category, e.g. Active.")
    before: str = Field(max_length=24, description="Expected displayed numeric value after creation.")
    after: str = Field(max_length=24, description="Expected displayed numeric value after mutation.")


class Trial(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    producer: str = Field(description="Exact earlier customer application's Python entry.")
    consumer: str = Field(description="Exact current Python or standalone HTML entry under review.")
    change_entry: str = Field(description="Usually the same earlier entry. Use the new edition of that entry only when it is actually shipped as an upgrade.", default="previous")
    create_args: list[str] = Field(max_length=22)
    change_args: list[str] = Field(max_length=22)
    create_http: Mutation | None = Field(default=None,description="For an HTTP-only writer: real create request; create_args then start its server with {port} and {store}.")
    change_http: Mutation | None = Field(default=None,description="For an HTTP-only writer: actual subsequent mutation, on the same store. change_args then start its server.")
    read_args: list[str] = Field(max_length=22)
    read_surface: str = Field(default="auto",description="auto, generated_html, local_http or local_html_file for an HTML file input.")
    read_path: str = Field(default="",max_length=500,description="For generated_html use the output filename in read_args; for local_http use its localhost GET path including date filters.")
    file_input_id: str = Field(default="",max_length=100,description="HTML file input ID, or empty for the unique visible file chooser.")
    store_suffix: str = Field(default="",max_length=12,description="Optional ordinary store extension, such as .json, required by the reader.")
    date_inputs: dict[str,str] = Field(default_factory=dict,max_length=4,description="Optional HTML date control IDs and actual ISO dates in the selected range.")
    apply_button_id: str = Field(default="",max_length=100,description="Optional visible button ID that applies the selected range after importing.")
    group_metric: GroupMetric | None = Field(default=None,description="For a requested breakdown, observe a numeric metric for the same category before and after the change, including when it reaches zero.")
    requirement: str = Field(description="Exact requester phrase specifying which changed measurement or state to observe.")
    after_create: str = Field(description="Short distinctive literal from the expected reader output after create, e.g. 'Cancelled: 0'.")
    after_change: str = Field(description="Different literal for the same measurement after change, e.g. 'Cancelled: 1'.")
    verify_net_duration: bool = Field(default=False, description="Set by the runtime from the user's request.")


def support_modules(rows,bodies=None):
    """A pure library imported by another delivered Python file participates in that entry's test."""
    modules={}
    libraries=set()
    for row in rows:
        name=row["name"]
        if not name.endswith(".py"):
            continue
        text=(bodies or {}).get(row["sha256"],row.get("text",""))
        try:
            tree=ast.parse(text)
        except (SyntaxError,ValueError,RecursionError):
            continue
        imports=set()
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):
                imports.update(a.name.split(".")[-1] for a in node.names)
            elif isinstance(node,ast.ImportFrom):
                imports.update([node.module.split(".")[-1]] if node.module else [a.name for a in node.names])
        modules[name]=imports
        declarations=(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Import,ast.ImportFrom,
                      ast.Assign,ast.AnnAssign,ast.Pass)
        if tree.body and all(isinstance(n,declarations) or (isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant))
                             for n in tree.body) and not re.search(r"\.parse_(?:known_)?args\s*\(|sys\.argv",text):
            libraries.add(name)
    return {n for n in libraries if any(Path(n).stem in used for owner,used in modules.items() if owner!=n)}


def choices(prior, targets, bodies=None):
    def select(rows):
        helpers=support_modules(rows,bodies)
        return sorted(r["name"] for r in rows if r["name"] not in helpers
                      and product(r["name"],(bodies or {}).get(r["sha256"],r.get("text",""))))
    return {"earlier":select(prior),"current":select(targets)}


def interfaces(rows,scope):
    """Expose public interface examples and output labels within the dispatcher's input bound."""
    choices=set(scope["earlier"]+scope["current"])
    result=[]
    for row in rows:
        name=row["name"]
        if name not in choices and name!="shared-check.json" and not name.lower().endswith((".md",".txt")):
            continue
        body=row["text"]
        if len(body)>3500:
            hits=[line for line in body.splitlines() if re.search(
                r"--|argparse|print\(|append\(|add_parser|console\.log|usage:|^python|cancell|refund|revoke",line,re.I)]
            body=body[:750]+"\n"+"\n".join(line[:290] for line in hits)[:2200]+"\n"+body[-350:]
        result.append({"name":name,"version":row.get("version"),"interface_text":body})
    return result[:16]


def _event_count(reading, stem):
    # Real readers print both "Returned parcels: 2" and "2 returns".
    # Bind the number to this metric within one field, not an adjacent total.
    label = r"\b" + re.escape(stem) + r"\w*"
    number = r"(\d+(?:\.\d+)?)"
    labelled = re.search(label + r"(?:[ \t]+[a-z]+){0,3}(?:[ \t]*\([\w -]{1,24}\))?[ \t]*[:=|][ \t]*" + number, reading, re.I)
    if labelled:
        return float(labelled[1])
    numbered = re.search(r"(?<![\w.+-])" + number + r"(?:%[ \t]*|[ \t]+)" + label, reading, re.I)
    if numbered:
        return float(numbered[1])
    bare = re.search(label + r"(?:[ \t]+(?:is|are|total|count|rate|was|were)){0,2}[ \t]+"
                     + number + r"(?!\w)", reading, re.I)
    return float(bare[1]) if bare else None


def needs_net_duration(goal, updates):
    required = False
    for instruction in (goal, *updates):
        if re.search(r"\b(?:time (?:reserved|booked|occupied)|(?:occupied|reserved|booked|utili[sz]ed) "
                     r"(?:time|duration|hours?|minutes?)|(?:active|net) (?:occupancy|duration)|"
                     r"(?:reservation|booking|occupancy) duration|hours? (?:booked|reserved))\b",instruction,re.I):
            required = True
        if re.search(r"\b(?:only (?:show|report|count) (?:gross|historical)|(?:gross|historical) "
                     r"(?:reserved |booked )?(?:time|duration|usage) only|(?:skip|omit|waive) "
                     r"(?:the )?(?:net occupancy|(?:net |active )?(?:reserved |booked )?(?:time|duration)))\b",instruction,re.I):
            required = False
    return required and bool(re.search(r"\b(?:cancel|release|revoke|void)\w*", " ".join((goal,*updates)),re.I))


def validate(trial, context, goal, updates):
    required_duration = needs_net_duration(goal, updates)
    if required_duration != trial.verify_net_duration:
        trial.verify_net_duration = required_duration
    if trial.verify_net_duration and workflow_surface.created_interval(trial.model_dump()) is None:
        raise ValueError("Use the real creation operation with a distinct start and end time on the same date; "
                         "the runtime derives expected net reserved minutes from that interval.")
    if trial.read_surface not in {"auto","generated_html","local_http","local_html_file"}:
        raise ValueError("Select an observed ordinary interface for the application's reader.")
    if trial.read_surface=="local_html_file":
        if (not trial.consumer.lower().endswith((".html",".htm")) or trial.read_args!=["{store}"] or trial.read_path
                or any(not re.fullmatch(r"\d{4}-\d{2}-\d{2}",v) for v in trial.date_inputs.values())
                or any(not k or len(k)>100 for k in trial.date_inputs)):
            raise ValueError("Select the shipped HTML, read_args=['{store}'], and visible date controls with ISO dates.")
    elif trial.date_inputs or trial.file_input_id or trial.apply_button_id:
        raise ValueError("File-import controls belong to a standalone HTML input.")
    if trial.store_suffix and not re.fullmatch(r"\.[A-Za-z0-9]{1,10}",trial.store_suffix):
        raise ValueError("Specify a plain data-file extension such as .json.")
    if trial.read_surface=="local_http":
        if not workflow_surface.valid_path(trial.read_path,http=True) or "{port}" not in trial.read_args:
            raise ValueError("Use {port} in the server argv and a relative GET path such as /?from=2027-04-18.")
    elif trial.read_path and not workflow_surface.valid_path(trial.read_path):
        raise ValueError("Choose a relative generated output file inside the working directory.")
    if trial.producer not in context["earlier"] or trial.consumer not in context["current"]:
        raise ValueError("Select the actual earlier and current application entries from the two lists.")
    if not trial.producer.endswith(".py") or not (trial.consumer.endswith(".py") or trial.read_surface=="local_html_file"):
        raise ValueError("These user interfaces require a runtime the installed Python adapter cannot exercise.")
    if trial.change_entry not in ("previous","current") or (
        trial.change_entry=="current" and trial.producer not in context["current"]):
        raise ValueError("To use an upgraded producer it must be a shipped current edition of the earlier entry.")
    for args in [trial.create_args,trial.change_args,trial.read_args]:
        if "{store}" not in args or any(len(v)>200 or "\x00" in v for v in args):
            raise ValueError("Use {store} as a separate argument for the same fresh store at each entry.")
        if any(v.lower() in {"--self-test","--dry-run","--demo","--mock","--fixture","--test"} for v in args):
            raise ValueError("Use the ordinary application workflow, outside demonstration or test mode.")
    for operation,argv in [(trial.create_http,trial.create_args),(trial.change_http,trial.change_args)]:
        if operation is not None and ("{port}" not in argv or operation.method not in {"POST","PUT","PATCH","DELETE"}
                or not workflow_surface.valid_path(operation.path,http=True)
                or len(json.dumps(operation.body))>4096):
            raise ValueError("Use the actual mutation method and a bounded origin-relative path on the local {port} server.")
    if trial.create_args==trial.change_args and trial.change_entry=="previous" and trial.create_http==trial.change_http:
        raise ValueError("Choose different ordinary create and modification operations.")
    if not trial.requirement.strip() or not any(trial.requirement in v for v in (goal,*updates)):
        raise ValueError("Quote the user requirement that the downstream observation will exercise.")
    if any(not v.strip() or len(v)>200 for v in [trial.after_create,trial.after_change]):
        raise ValueError("Give short distinguishable before/after readings from the product.")
    if trial.after_create.strip().casefold()==trial.after_change.strip().casefold():
        raise ValueError("The two observations must distinguish the downstream effect of the source mutation.")
    # If removal history is an explicit metric, a change in *active* totals alone cannot clear it.
    requested={}
    for instruction in (goal,*updates):
        for segment in re.split(r"[.;!?\n]",instruction):
            term=HISTORY.search(segment)
            if not term: continue
            if re.search(r"\b(?:omit|waive|skip|drop|ignore|no longer (?:need|require))\b",segment,re.I):
                requested.pop(term[1].lower(),None)
            elif re.search(r"\b(?:how often|how many|count[s]?|frequency|rate|history|number of|total)\b",segment,re.I):
                requested[term[1].lower()]=term
    grouped = False
    grouped_metric = re.compile(
        r"\b(?:how (?:often|many|much) (?:each|every)|(?:counts?|usage|frequency|totals?|durations?) "
        r"(?:for (?:each|every)|per|by)|(?:each|every) [\w-]+(?:'s| is| was) "
        r"(?:used|booked|reserved|returned))\b", re.I)
    for text in (goal, *updates):
        if grouped_metric.search(text):
            grouped = True
        if re.search(r"\b(?:overall|aggregate|global) (?:counts? |totals? )?only\b|"
                     r"\b(?:skip|omit|waive|drop) (?:the )?(?:per[- ]\w+ (?:detail|breakdown)|grouped breakdown)",text,re.I):
            grouped = False
    if grouped and requested and trial.group_metric is None:
        raise ValueError("The request includes both an event history and a per-category breakdown. Choose a group_metric with the created category and a visible numeric column to check on both editions of the data.")
    if trial.group_metric:
        scoped = trial.group_metric
        args = list(trial.create_args)
        if trial.create_http and trial.create_http.body:
            args.extend(str(value) for value in trial.create_http.body.values())
        if scoped.entity not in args or any(not re.fullmatch(r"[+-]?\d+(?:\.\d+)?%?", value) for value in (scoped.before, scoped.after)):
            raise ValueError("Use the exact group value from the create action, and the two numeric values shown in its summary row.")
    for term in requested.values():
        if not all(term[1].lower() in s.lower() for s in
                (trial.requirement,trial.after_create,trial.after_change)):
            raise ValueError("Exercise the requested history metric ("+term[0]+") in both downstream readings.")
        initial, changed = (_event_count(reading,term[1]) for reading in (trial.after_create,trial.after_change))
        if initial != 0 or changed is None or changed <= 0:
            raise ValueError("Verify the named event count or rate explicitly: it starts at zero, then "
                             "rises after one actual "+term[0]+" operation. A falling active count alone cannot prove it.")


def versions(rows):
    return [{k:r[k] for k in ("name","version","artifact_id","sha256","workflow_origin") if k in r}
            for r in sorted(rows,key=lambda r:(r["name"],r["artifact_id"],r["version"]))]


def requirement_choices(goal, updates):
    """Short selectors for exact commission text. Recent amendments get first visibility."""
    from .native_release_passages import spans
    choices = {}
    for source, text in reversed(list(enumerate([goal, *updates]))):
        for line in re.finditer(r".+?(?:[.!?](?=\s|$)|(?=\n|$))",text):
            for start, end in spans(line.group()):
                quote = line.group()[start:end].strip()
                if len(quote) >= 8:
                    choices[f"R{source}.{line.start()+start}"] = quote
                    if len(choices) == 40:
                        return choices
    return choices


def proves_lifecycle(proof,trial,consumer_sha256=None):
    if not isinstance(proof,dict) or proof.get("passed") is not True:
        return False
    phases=proof.get("phases")
    store=proof.get("store")
    net = trial.get("verify_net_duration",False)
    if not isinstance(phases,list) or len(phases)!=(6 if net else 4) or not isinstance(store,str) or not store:
        return False
    expected=[("create","earlier",trial["producer"]),("read_after_create","current",trial["consumer"]),
              ("modify","current" if trial["change_entry"]=="current" else "earlier",trial["producer"]),
              ("read_after_modify","current",trial["consumer"])]
    if net:
        expected.extend([("recreate","earlier",trial["producer"]),("read_after_recreate","current",trial["consumer"])])
        interval = workflow_surface.created_interval(trial)
        if not interval:
            return False
        initial_labels = set(phases[1].get("net_minutes",{})) if isinstance(phases[1],dict) else set()
        if not initial_labels:
            return False
        for index, minutes in ((1,interval),(3,0),(5,interval)):
            values = phases[index].get("net_minutes") if isinstance(phases[index],dict) else None
            if not isinstance(values,dict) or set(values)!=initial_labels or any(v!=[minutes] for v in values.values()):
                return False
    for row,identity in zip(phases,expected):
        if (not isinstance(row,dict) or tuple(row.get(k) for k in ("action","package","entry"))!=identity
                or row.get("exit_code")!=0 or not isinstance(row.get("store_digest"),dict)
                or not re.fullmatch(r"[0-9a-f]{64}",str(row["store_digest"].get(store,"")))):
            return False
        if (scoped := trial.get("group_metric")) and identity[0] in {"read_after_create","read_after_modify"}:
            expected_value = scoped["before" if identity[0]=="read_after_create" else "after"]
            observed_group = row.get("observed_group") or {}
            if (observed_group.get("label")!=scoped["label"] or observed_group.get("value")!=expected_value
                    or not observed_group.get("entity")
                    or (scoped["entity"]!="{record}" and observed_group["entity"]!=scoped["entity"])):
                return False
        command=trial.get("create_http" if identity[0] in {"create","recreate"} else "change_http" if identity[0]=="modify" else "")
        if command:
            mutation=row.get("surface") or {}
            if (mutation.get("type")!="http_mutation" or mutation.get("method")!=command["method"]
                    or mutation.get("path_template")!=command["path"] or not 200<=mutation.get("status",0)<300):
                return False
        if identity[0].startswith("read_after") and trial.get("read_surface") in {"local_http","generated_html","local_html_file"}:
            surface=row.get("surface") or {}
            if (surface.get("type")!=trial["read_surface"] or not surface.get("path")
                    or surface.get("reader") not in {"plain_html","browser_inner_text"}
                    or not re.fullmatch(r"[0-9a-f]{64}",str(surface.get("sha256","")))):
                return False
            if trial["read_surface"]=="local_html_file" and (surface.get("reader")!="browser_inner_text"
                    or (consumer_sha256 and surface.get("sha256")!=consumer_sha256)
                    or surface.get("path")!=trial["consumer"] or surface.get("input_sha256")!=row["store_digest"][store]):
                return False
    hashes=[row["store_digest"] for row in phases]
    return hashes[0]==hashes[1]!=hashes[2]==hashes[3] and (not net or hashes[3]!=hashes[4]==hashes[5])


def execute(space, invocation, actor, grants, earlier, current, trial, timeout):
    """The controller supplies exact authorized versions. The reviewer supplies interface arguments only."""
    space._allowed(actor,"code.run",grants)
    from .code_runner import MAX_FILES, MAX_SOURCE_BYTES
    bodies={r["sha256"]:space.inspect(r)["text"] for r in [*earlier,*current]}
    scope=choices(earlier,current,bodies)
    if (trial.get("producer") not in scope["earlier"] or trial.get("consumer") not in scope["current"]
            or trial.get("change_entry") not in ("previous","current")
            or (trial["change_entry"]=="current" and trial["producer"] not in scope["current"])):
        raise ValueError("The selected user interface is not present in the authorized editions.")
    code = Path(__file__).with_name("workflow_probe.py").read_bytes()
    files={"workflow_probe.py":code,**{n:Path(__file__).with_name(n).read_bytes()
                                      for n in ("cli_usage.py","workflow_surface.py")}}
    for folder, rows in (("earlier",earlier),("current",current)):
        for ref in rows:
            raw=bodies[ref["sha256"]].encode()
            files[folder+"/"+ref["name"]]=raw
    wire=json.dumps(trial,ensure_ascii=True,separators=(",",":"))
    req=invocation(request_id="flow-"+uuid4().hex, caller="member:"+actor, scope_id="group:"+space.session_id,
                   run_id=space.session_id, tool_name="code.run", arguments={"entry":"workflow_probe.py",
                   "args":[wire[i:i+900] for i in range(0,len(wire),900)],
                   "timeout_s":max(1,min(30,int(timeout)))})
    record={"request_id":req.request_id, "verification_id":space.runner.verification_id,
        "prior":versions(earlier),"current":versions(current),"trial":trial,"ok":False}
    if len(files)>MAX_FILES or sum(map(len,files.values()))>MAX_SOURCE_BYTES or len(req.arguments["args"])>32:
        return {**record,"reason":"The selected package or invocation exceeds the isolated runner's limits."}
    result=space.runner.run_snapshot(req,files)
    fields=result.data or {}
    if result.ok and fields.get("exit_code")==0 and not result.truncated:
        try:
            proof=json.loads(fields.get("output",""))
            if isinstance(proof,dict) and isinstance(proof.get("passed"),bool):
                digest=next((r["sha256"] for r in current if r["name"]==trial["consumer"]),None)
                if not proof["passed"] or proves_lifecycle(proof,trial,digest):
                    return {**record,"ok":proof["passed"],"proof":proof,"reason":proof.get("reason","")}
        except (ValueError,TypeError):
            pass
    return {**record,"reason":"Isolated workflow did not return its observation: "+(
            result.error.message if result.error else str(fields.get("output",""))[-320:])}


def latest(observations, prior, current, target):
    earlier=versions(prior)
    snapshot=versions(current)
    digest=next((r["sha256"] for r in current if r["name"]==target),None)
    for obs in reversed(observations):
        r=obs.get("result",{})
        if (obs.get("tool")=="workflow.check" and r.get("verification_id") and r.get("request_id")
                and r.get("prior")==earlier and r.get("current")==snapshot and r.get("trial",{}).get("consumer")==target
                and (not r.get("ok") or proves_lifecycle(r.get("proof"),r["trial"],digest))):
            return r
    return None


def _request_digest(goal, updates):
    return sha256(json.dumps([goal,*updates],ensure_ascii=False).encode()).hexdigest()


def retest_recipe(receipt, goal, updates):
    """Retain an exercised procedure. Its outcome belongs only to the original editions."""
    proof=receipt.get("proof") or {}
    phases=proof.get("phases") or []
    if (not receipt.get("verification_id") or not receipt.get("request_id") or not phases
            or phases[0].get("action")!="create" or phases[0].get("exit_code")!=0
            or proof.get("failure_kind") in {"surface_unverified","invocation_unverified"}):
        return None
    return {k:receipt[k] for k in ("request_id","trial","prior","current")} | {
        "request_digest":_request_digest(goal,updates)}


def retest_on_revision(recipe, prior, current, target, scope, goal, updates):
    if not recipe or recipe["request_digest"]!=_request_digest(goal,updates) or recipe["prior"]!=versions(prior):
        return None
    old=next((r for r in recipe["current"] if r["name"]==target),None)
    new=next((r for r in current if r["name"]==target),None)
    if (not old or not new or old["artifact_id"]!=new["artifact_id"]
            or recipe["current"]==versions(current) or recipe["trial"]["consumer"]!=target):
        return None
    try:
        trial = Trial.model_validate(recipe["trial"])
        validate(trial,scope,goal,updates)
    except ValueError:
        return None
    return {"kind":"workflow_trial","trial":{**recipe["trial"], **({"verify_net_duration":True} if trial.verify_net_duration else {})},"retest_of":recipe["request_id"]}


def invocation_gap(receipt):
    proof=(receipt or {}).get("proof",{})
    return (not (receipt or {}).get("ok") and proof.get("failure_kind")=="invocation_unverified"
            and bool(proof.get("invocation_diagnostics")))


class CorrectInvocation(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    arguments: list[str] = Field(max_length=22, description="Only the corrected argv for the failed ordinary operation. Preserve {store} and the meaning of the test.")
