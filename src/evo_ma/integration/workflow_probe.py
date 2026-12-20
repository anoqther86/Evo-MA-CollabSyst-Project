"""Controller-owned program, executed only inside the isolated snapshot runner."""
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile


def state(store):
    """Capture the shared file and, for SQLite, its durable write-ahead log."""
    entries={}
    for p in (store,Path(str(store)+"-wal")):
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_size>8*1024*1024)):
            raise ValueError("Store is not a bounded ordinary file.")
        if p.exists():
            entries[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
    return entries


def contains(body, expected):
    normalized=lambda s:" ".join(s.casefold().split())
    expected=normalized(expected)
    bound=r"(?!\w|[.,]\d)" if expected[-1:].isdigit() else r"(?!\w)"
    literal=re.escape(expected)
    # Browser cards place the metric label and its value in separate elements.
    if match:=re.fullmatch(r"(.+?)\s*[:=|]\s*(\d+(?:\.\d+)?%?)",expected):
        literal=re.escape(match[1].strip())+r"(?:\s*[:=|]\s*|\s+)"+re.escape(match[2])
    return bool(re.search(r"(?<!\w)"+literal+bound,normalized(body)))


def metric(expected):
    value=r"([+-]?\d+(?:\.\d+)?%?)"
    clean=" ".join(expected.casefold().split())
    if m:=re.fullmatch(r"(.+?)(?:\s*[:=|]\s*|\s+)"+value,clean):
        return m[1].strip(),m[2]
    if m:=re.fullmatch(value+r"\s+(.+)",clean):
        return m[2].strip(),m[1]
    return None


def metric_key(label):
    # A row qualifier is an identity. Only explicitly aggregate qualifiers may vary.
    group, sep, field = " ".join(label.casefold().split()).rpartition(" / ")
    field = re.sub(r"^(?:total|overall|aggregate)\s+(?=\w)", "", field)
    field = re.sub(r"\s*\((?:overall|total|aggregate)\)$", "", field)
    return (group if sep else "", field)


def observed(body, expected, page):
    parsed=metric(expected)
    if not parsed:
        return contains(body,expected)
    label,wanted=parsed
    key=metric_key(label)
    fields=list(page.get("metric_fields",[]))
    # Inline list entries often put label and value in one text node. A complete
    # labelled line is evidence; nearby table cells and other rooms are not.
    for line in body.splitlines():
        if "\t" in line:
            continue
        if pair:=metric(line.strip()):
            fields.append(pair)
    values={value for title,value in fields if metric_key(title)==key}
    return values == {wanted}


def created_identifier(output):
    """Bind a server-issued ID only if its successful public response names one unique ID."""
    identifier = r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}"
    try:
        result = json.loads(output)
    except ValueError:
        ids = re.findall(rf"(?i)\b(?:[a-z]+[_ -])?id\b\s*(?:[:=#]\s*|\s+)({identifier})(?=[\s)\],;]|$)",output)
    else:
        ids = []
        def visit(value):
            if isinstance(value,dict):
                for name,item in value.items():
                    if (name.lower()=="id" or name.lower().endswith("_id")) and type(item) in (int,str):
                        ids.append(str(item))
                    else:
                        visit(item)
            elif isinstance(value,list):
                for item in value:
                    visit(item)
        visit(result)
    choices = set(ids)
    if len(choices)!=1:
        return None
    value = choices.pop()
    return value if re.fullmatch(identifier,value) and not value.endswith(".") and ".." not in value else None


if __package__:
    from .cli_usage import commands, option_scope, parser_rejected
    from . import workflow_surface as surface
else:
    from cli_usage import commands, option_scope, parser_rejected
    import workflow_surface as surface


def inspect(root,spec):
    phases=[]
    diagnostics=[]
    corrected={}
    failure_kind="behavior_failed"
    launch=("import runpy,sys; from pathlib import Path; "
            "sys.argv=sys.argv[1:];sys.path.insert(0,str(Path(sys.argv[0]).parent));"
            "runpy.run_path(sys.argv[0],run_name='__main__')")
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)
        source_dir=path/"state"; source_dir.mkdir()
        suffix=spec.get("store_suffix","")
        if suffix and not re.fullmatch(r"\.[a-zA-Z0-9]{1,10}",suffix):
            raise ValueError("Invalid generated data file extension.")
        store=source_dir/("state-"+secrets.token_hex(8)+suffix)
        author_dir=path/"writer"; author_dir.mkdir()
        record="record-"+secrets.token_hex(6)
        created_id = None
        def run(label,package,entry,argv):
            nonlocal failure_kind
            cwd=author_dir
            reading=label.startswith("read_after")
            page={}
            if reading:
                cwd=path/label; cwd.mkdir()
                allowed={store.name+suffix for suffix in ("","-shm","-wal","-journal",".lock")}
                if any(p.name not in allowed for p in source_dir.iterdir()):
                    raise ValueError("The source produced additional files alongside the selected store. "
                                     "A multi-file data transfer needs its own verified interface.")
            def invoke(args,directory):
                with tempfile.TemporaryFile() as output:
                    proc=subprocess.run([sys.executable,"-I","-B","-c",launch,str(root/package/entry),*args],
                        cwd=directory,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,timeout=5)
                    output.seek(0)
                    raw=output.read(32769)
                if len(raw)>32768:
                    raise ValueError(label+": user interface output exceeded the verification limit.")
                return proc.returncode,raw.decode(errors="replace")
            def execute(args):
                nonlocal page
                def arguments(value):
                    value=value.replace("{record}",record)
                    if "{created_id}" in value:
                        if label!="modify" or created_id is None:
                            raise surface.UnverifiedSurface("The creation reply must identify one public record ID to use {created_id} in the change operation.")
                        return value.replace("{created_id}",created_id)
                    return value
                concrete=[arguments(v).replace("{store}",str(store)) for v in args]
                read_path=(spec.get("read_path") or "").replace("{record}",record)
                operation=spec.get("create_http" if label in {"create","recreate"} else "change_http" if label=="modify" else "")
                if operation:
                    data=operation.get("body")
                    if data is not None:
                        data={k:arguments(v) if isinstance(v,str) else v for k,v in data.items()}
                    route=arguments(operation["path"])
                    server=[sys.executable,"-I","-B","-c",launch,str(root/package/entry),*concrete]
                    result,text,page=surface.http_read(server,cwd,route,{**operation,"body":data})
                    return result,text
                if reading and spec.get("read_surface")=="local_html_file":
                    result,text,page=surface.import_html(root/package/entry,store,entry,spec)
                    return result,text
                if reading and spec.get("read_surface")=="local_http":
                    server=[sys.executable,"-I","-B","-c",launch,str(root/package/entry),*concrete]
                    rc,text,page=surface.http_read(server,cwd,read_path)
                    return rc,text
                rc,text=invoke(concrete,cwd)
                if reading and not rc:
                    rendered=surface.generated(cwd,read_path)
                    if rendered:
                        text,page=rendered
                    elif spec.get("read_surface")=="generated_html":
                        raise surface.UnverifiedSurface("No generated HTML found in the reader's fresh output directory.")
                return rc,text
            key=(package,entry,tuple(argv))
            used=corrected.get(key,argv)
            before=state(store)
            code,content=execute(used)
            if parser_rejected(code,content) and state(store)==before:
                with tempfile.TemporaryDirectory(dir=path) as help_dir:
                    def help_for(args):
                        try:
                            rc,out=invoke([*args,"--help"],help_dir)
                        except (OSError,subprocess.TimeoutExpired,ValueError):
                            return ""
                        return out[:2200] if not rc else ""
                    general=help_for([])
                    command=next((v for v in used if v in commands(general)),None)
                    sub=help_for([command]) if command else ""
                diagnostic={"action":label,"entry":entry,"package":package,"argv":used,
                    "error":content[-600:],"root_help":general,"command_help":sub}
                diagnostics.append(diagnostic)
                fixed=option_scope(used,command,general,sub) if command and sub and key not in corrected else None
                if fixed:
                    corrected[key]=fixed
                    diagnostic["corrected_argv"]=fixed
                    code,content=execute(fixed)
                if parser_rejected(code,content) and state(store)==before:
                    failure_kind="invocation_unverified"
                    diagnostic["remaining_error"]=content[-600:]
            group_observation = {}
            scoped = spec.get("group_metric")
            if label in {"read_after_create","read_after_modify"} and scoped and not code:
                entity = scoped["entity"].replace("{record}",record)
                value = scoped["before" if label=="read_after_create" else "after"]
                header = scoped["label"]
                title = (entity + " / " + header).casefold()
                rows = [v for k,v in page.get("metric_fields",[]) if k.casefold()==title]
                if not rows and not page:
                    # A public terminal table can expose the same row and column relation.
                    header_cells = []
                    for line in content.splitlines():
                        cells = [c.strip() for c in re.split(r"\t+|\s*\|\s*| {2,}",line.strip(" |"))]
                        if header.casefold() in [c.casefold() for c in cells]:
                            header_cells = [c.casefold() for c in cells]
                        elif header_cells and len(cells)==len(header_cells) and cells[0].casefold()==entity.casefold():
                            rows.append(cells[header_cells.index(header.casefold())])
                group_observation = {"entity":entity,"label":header,"value":rows[0] if len(set(rows))==1 else None}
            net_values = None
            if reading and spec.get("verify_net_duration") and not code:
                subject = scoped["entity"].replace("{record}", record) if scoped else None
                net_values = surface.net_measurements(content, page, subject)
            if "metric_fields" in page:
                wanted={metric_key(m[0]) for s in (spec["after_create"],spec["after_change"]) if (m:=metric(s))}
                page["metric_fields"]=[pair for pair in page["metric_fields"] if metric_key(pair[0]) in wanted][:32]
            phases.append({"action":label,"package":package,"entry":entry,"exit_code":code,
                           "store_digest":state(store),"output_excerpt":content[:720],
                           **({"surface":page} if page else {}),
                           **({"net_minutes":net_values} if net_values is not None else {}),
                           **({"observed_group":group_observation} if group_observation else {})})
            if group_observation and group_observation["value"]!=value:
                if label=="read_after_create" and not rows:
                    raise surface.UnverifiedSurface(f"Could not read the requested {entity!r} row and {header!r} metric after creation.")
                raise ValueError(f"After {label} the visible row for {entity!r}, column {header!r}, should show {value}; observed {rows!r}.")
            if code:
                raise ValueError(label+": user operation returned exit "+str(code)+": "+content[-350:])
            return content
        try:
            reply=run("create","earlier",spec["producer"],spec["create_args"])
            if "{created_id}" in json.dumps([spec["change_args"],spec.get("change_http")]):
                created_id=created_identifier(reply)
                if created_id is None:
                    raise surface.UnverifiedSurface("The producer creation reply did not expose one unambiguous public record ID.")
                phases[0]["created_id"]=created_id
            created=state(store)
            if store.name not in created:
                raise ValueError("The previous application's ordinary create action produced no shared store.")
            first=run("read_after_create","current",spec["consumer"],spec["read_args"])
            if created!=state(store):
                raise ValueError("The read operation altered the source store before modification.")
            run("modify","current" if spec["change_entry"]=="current" else "earlier",spec["producer"],spec["change_args"])
            changed=state(store)
            if store.name not in changed or changed==created:
                raise ValueError("The source modification did not change the same stored records.")
            second=run("read_after_modify","current",spec["consumer"],spec["read_args"])
            if changed!=state(store):
                raise ValueError("The read operation altered the modified store.")
            for body,wanted,old,stage,phase in [(first,spec["after_create"],spec["after_change"],"creation",phases[1]),
                                           (second,spec["after_change"],spec["after_create"],"modification",phases[3])]:
                wanted=wanted.replace("{record}",record)
                old=old.replace("{record}",record)
                page=phase.get("surface",{})
                if not observed(body,wanted,page) or observed(body,old,page):
                    raise ValueError("After "+stage+" the actual downstream display did not distinguish the expected "
                                     +repr(wanted)+" from "+repr(old)+". Observed: "+body[:430])
            if spec.get("verify_net_duration"):
                minutes = surface.created_interval(spec)
                if not minutes:
                    raise surface.UnverifiedSurface("No unambiguous interval was established by the real creation operation.")
                run("recreate","earlier",spec["producer"],spec["create_args"])
                recreated = state(store)
                if store.name not in recreated or recreated == changed:
                    raise ValueError("Rebooking the same interval did not change the same producer store.")
                run("read_after_recreate","current",spec["consumer"],spec["read_args"])
                if recreated != state(store):
                    raise ValueError("The downstream rebooking read changed the producer store.")
                labels = set(phases[1]["net_minutes"])
                if not labels:
                    raise surface.UnverifiedSurface("Could not identify the requested occupied duration in the user-visible "
                                                    "summary or the selected category's row; no net-occupancy clearance.")
                for i, expected_minutes in ((1,minutes),(3,0),(5,minutes)):
                    values = phases[i]["net_minutes"]
                    if set(values)!=labels or any(amounts!=[expected_minutes] for amounts in values.values()):
                        readings = [phases[j]["net_minutes"] for j in (1,3,5)]
                        raise ValueError(f"After creation, cancellation and rebooking of the same interval, the actual "
                                         f"net reserved time should be {minutes}, 0, {minutes} minutes. "
                                         f"The downstream customer interface showed {readings!r}. Exclude cancelled "
                                         "time from net occupancy; cumulative history may be labelled separately.")
            return {"passed":True,"phases":phases,"store":store.name,"requirement":spec["requirement"],
                    "invocation_diagnostics":diagnostics}
        except (ValueError,OSError,subprocess.TimeoutExpired) as exc:
            if isinstance(exc,surface.UnverifiedSurface):
                failure_kind="surface_unverified"
            return {"passed":False,"phases":phases,"store":store.name,"reason":str(exc)[:850],
                    "failure_kind":failure_kind,"invocation_diagnostics":diagnostics}


if __name__=="__main__":
    print(json.dumps(inspect(Path(__file__).resolve().parent,json.loads("".join(sys.argv[1:]))),ensure_ascii=True))
