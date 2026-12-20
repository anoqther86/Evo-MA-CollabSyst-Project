"""Consecutive real processes in one ephemeral delivery, under an existing code.run grant."""
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from .code_runner import entry_arguments
from .native_space import _Invocation


class ProcessTrial(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True)
    kind: Literal["process_trial"]
    entry: str
    steps: list[list[str]] = Field(min_length=2,max_length=6)
    stdin_lines: list[list[str]] = Field(default_factory=list,max_length=6)


def validate(raw, entries):
    request=ProcessTrial.model_validate(raw)
    if request.entry not in entries or not request.entry.endswith(".py"):
        raise ValueError("Select a pinned Python entry for a process trial.")
    for step in request.steps:
        entry_arguments(step)
    if request.stdin_lines:
        if len(request.stdin_lines)!=len(request.steps):
            raise ValueError("Provide one input script per process.")
        for lines in request.stdin_lines:
            entry_arguments(lines)
            if any("\n" in v or "\r" in v for v in lines) or sum(len(v.encode())+1 for v in lines)>4096:
                raise ValueError("Provide at most 4096 bytes of single-line answers per step.")
    return request.model_dump(exclude_defaults=True)


def run(space, actor, grants, snapshot, raw, timeout):
    if not space.runner or not {"files.read","code.run"} <= set(grants):
        raise ValueError("A process trial needs assigned reads and verified execution.")
    trial=validate(raw,snapshot)
    driver=Path(__file__).with_name("process_probe.py").read_bytes()
    files={"process_probe.py":driver,"plan.json":json.dumps(trial).encode()}
    versions=[]
    for name,ref in sorted(snapshot.items()):
        data=space.inspect(ref)["text"].encode()
        if ref["name"]!=name or sha256(data).hexdigest()!=ref["sha256"]:
            raise ValueError("The process trial snapshot changed.")
        files["app/"+name]=data
        versions.append({k:ref[k] for k in ("artifact_id","version","owner","name","sha256")})
    request=_Invocation(request_id="sequence-"+uuid4().hex, caller="member:"+actor,
        scope_id="group:"+space.session_id,run_id=space.session_id,tool_name="code.run",
        arguments={"entry":"process_probe.py","timeout_s":max(1,min(30,int(timeout)))})
    receipt={"actor":actor,"request_id":request.request_id,"verification_id":space.runner.verification_id,
             "versions":versions,"driver_sha256":sha256(driver).hexdigest(),"trial":trial,
             "ok":False,"approval":False}
    result=space.runner.run_snapshot(request,files)
    data=result.data or {}
    if result.ok and not result.truncated and data.get("exit_code")==0:
        try:
            rows=json.loads(data["output"])
            if (isinstance(rows,list) and len(rows)==len(trial["steps"]) and
                    all(isinstance(r,dict) and r["index"]==index and type(r["exit"]) is int
                        and isinstance(r["output"],str) and type(r["truncated"]) is bool
                        for index,r in enumerate(rows,1))):
                return {**receipt,"ok":True,"steps":rows,
                        "interpretation":"Check each exit and read-back. This is a scoped trial, not a required check or verdict."}
        except (ValueError,KeyError,TypeError,RecursionError):
            pass
    return {**receipt,"reason":"No complete sequence receipt. Use a shorter trial or a documented example."}
