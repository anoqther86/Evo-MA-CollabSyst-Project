#!/usr/bin/env python3
"""Run one fixed Role B worker in the local WSL Apptainer installation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import sys
import time
import uuid

SANDBOX_ROOT = Path("/home/aurora/evocollab-sandbox")
IMAGE = SANDBOX_ROOT / "images/role-b-python311.sif"
V2_IMAGE = SANDBOX_ROOT / "images/role-b-v2-python311.sif"
REPAIR_IMAGE = SANDBOX_ROOT / "images/role-b-v2-repair-python311.sif"
V3_IMAGE = SANDBOX_ROOT / "images/role-b-v3-quoterepair-python311.sif"
V4_IMAGE = SANDBOX_ROOT / "images/role-b-v4-r6-python311.sif"
V4_REVIEWER_REPAIR_IMAGE = SANDBOX_ROOT / "images/role-b-v4-reviewer-r12-python311.sif"
APPLICATION_REPAIR_V4_IMAGE = SANDBOX_ROOT / "images/role-b-application-repair-v4-r6-python311.sif"
RESEARCH_RECOVERY_V42_IMAGE = SANDBOX_ROOT / "images/role-b-research-recovery-v42-r6-python311.sif"
APPLICATION_V4_IMAGE = SANDBOX_ROOT / "images/role-b-application-v4-r1-python311.sif"
PROVIDERS = ("deepseek", "hkust-deepseek")
AGENT_VERSIONS = ("v1", "v2", "v3", "v4")
BUDGET_PROFILES = ("legacy", "paired-v2", "repair-v2", "experiment-v3", "experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42")
MAX_CASE_BYTES = 1024 * 1024
OUTPUT_LIMIT = 1024 * 1024
TIMEOUT = 90.0
REPAIR_TIMEOUT = 180.0
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
SECRET_FIELDS = {"apikey", "credentials", "credential", "password", "secret",
                 "authorization", "accesstoken", "refreshtoken", "bearertoken"}


class CredentialSourceError(ValueError):
    """Safe startup error without credential contents."""


def validate_startup(provider: str, agent_version: str, budget_profile: str, reflection: bool = False,
                     cache_layout: bool = True):
    if provider not in PROVIDERS or agent_version not in AGENT_VERSIONS or budget_profile not in BUDGET_PROFILES:
        raise ValueError("Unsupported trusted startup profile.")
    if budget_profile == "legacy" and (provider != "deepseek" or agent_version != "v1"):
        raise ValueError("HKUST or agent v2 requires an explicit paired-v2 or repair-v2 profile.")
    if type(cache_layout) is not bool:
        raise ValueError("Cache layout must be a trusted boolean.")
    if not cache_layout and (budget_profile not in {"experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42"} or agent_version != "v4"):
        raise ValueError("Cache-layout ablation requires a v4 campaign and agent v4.")
    if budget_profile in {"application-v4", "application-repair-v4", "research-recovery-v42"} and (provider != "deepseek" or agent_version != "v4"):
        raise ValueError("Application v4 uses official DeepSeek and agent v4 only.")
    if budget_profile == "reviewer-repair-v4" and (provider != "deepseek" or agent_version != "v4"):
        raise ValueError("Reviewer repair v4 uses official DeepSeek and agent v4 only.")
    if budget_profile == "experiment-v4" and (provider != "deepseek" or agent_version not in {"v3", "v4"}):
        raise ValueError("Experiment v4 uses official DeepSeek and v3/v4 agents only.")
    if agent_version == "v4" and budget_profile not in {"experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42"}:
        raise ValueError("Agent v4 requires an explicit v4 campaign.")
    if ((budget_profile == "experiment-v3" and agent_version not in {"v2", "v3"})
            or (budget_profile not in {"experiment-v3", "experiment-v4"} and agent_version == "v3")):
        raise ValueError("Agent v3 requires experiment-v3; that campaign only compares v2 and v3.")
    if reflection and (budget_profile != "experiment-v3" or agent_version != "v3"):
        raise ValueError("Reflection requires trusted experiment-v3 and agent v3 startup.")


def reject_secret_fields(value):
    """Reject explicit credential fields before creating any on-disk snapshot."""
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = re.sub(r"[^a-z0-9]", "", key.lower())
            if normalized in SECRET_FIELDS or normalized.endswith("apikey"):
                raise ValueError("Case files cannot carry credential fields.")
            reject_secret_fields(child)
    elif isinstance(value, list):
        for child in value:
            reject_secret_fields(child)


def _invalid_constant(_):
    raise ValueError("Case JSON must contain finite values.")


def read_case(path: Path, real: bool) -> tuple[dict, str, str]:
    if path.is_symlink():
        raise ValueError("Case must be a regular file.")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("Case must be a regular file.")
        raw = handle.read(MAX_CASE_BYTES + 1)
    if len(raw) > MAX_CASE_BYTES:
        raise ValueError("Case exceeds the byte limit.")
    case = json.loads(raw, parse_constant=_invalid_constant)
    reject_secret_fields(case)
    if not isinstance(case, dict) or not isinstance(case.get("task"), dict) or not isinstance(case.get("context"), dict):
        raise ValueError("Case requires task and context objects.")
    task, context = case["task"], case["context"]
    role, scope = task.get("assigned_agent"), task.get("scope_id")
    if role not in {"researcher", "reviewer"}:
        raise ValueError("Only Researcher and Reviewer may use this launcher.")
    if not isinstance(scope, str) or IDENTIFIER.fullmatch(scope) is None:
        raise ValueError("Invalid task scope.")
    for name in ("task_id", "run_id"):
        if not isinstance(task.get(name), str) or IDENTIFIER.fullmatch(task[name]) is None:
            raise ValueError("Invalid task identity.")
    for name in ("messages", "memories"):
        entries = context.get(name, [])
        if not isinstance(entries, list):
            raise ValueError("Invalid scoped context.")
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("scope_id") != scope:
                raise ValueError("Context crosses the bound task scope.")
            if name == "memories" and entry.get("owner_agent") != role:
                raise ValueError("Memory crosses the bound role identity.")
    snapshot = {"task": task, "context": context}
    if not real:
        responses = case.get("model_responses", case.get("replies", []))
        if not isinstance(responses, list):
            raise ValueError("Mock responses must be a list.")
        snapshot["model_responses"] = responses
    return snapshot, role, scope


def _inside_root(path: Path) -> Path:
    """The trusted root and every existing mount component must be non-symlinks."""
    if not path.is_relative_to(SANDBOX_ROOT):
        raise ValueError("Mount escapes the fixed sandbox root.")
    for candidate in (path, *path.parents):
        if candidate.is_symlink():
            raise ValueError("Sandbox paths cannot contain symbolic links.")
    resolved = path.resolve()
    if not resolved.is_relative_to(SANDBOX_ROOT.resolve()):
        raise ValueError("Mount escapes the fixed sandbox root.")
    if any(character in str(resolved) for character in (":", ",", "\n", "\r")):
        raise ValueError("Unsupported mount path.")
    return resolved


def launcher_environment(real: bool, provider: str = "deepseek") -> dict[str, str]:
    import pwd

    account = pwd.getpwuid(os.getuid())
    runtime_dir = f"/run/user/{os.getuid()}"
    environment = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                   "HOME": account.pw_dir, "USER": account.pw_name, "LOGNAME": account.pw_name,
                   "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": runtime_dir,
                   "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime_dir}/bus"}
    if real:
        if os.environ.get("EVO_LLM_CREDENTIAL_PROVIDER") != provider:
            raise CredentialSourceError("Credential source does not match --provider; use Invoke-RoleBWithKey.ps1 with the same provider.")
        key = os.environ.get("EVO_LLM_API_KEY", "")
        if not 8 <= len(key) <= 4096 or not all(33 <= ord(char) <= 126 for char in key):
            raise CredentialSourceError("API key is unavailable; run Set-RoleBKey.ps1 and use its credential helper.")
        environment["APPTAINERENV_EVO_LLM_API_KEY"] = key
        environment["APPTAINERENV_EVO_LLM_CREDENTIAL_PROVIDER"] = provider
    return environment


def execution_limits():
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (16 * 1024 * 1024, 16 * 1024 * 1024))


def kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def capture_bounded(command: list[str], environment: dict[str, str], *, timeout: float | None = None) -> dict:
    timeout = TIMEOUT if timeout is None else timeout
    started = time.monotonic()
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, cwd="/", env=environment,
                               start_new_session=True, bufsize=0, preexec_fn=execution_limits)
    selector = selectors.DefaultSelector()
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    total_seen, stop_reason, killed_at = 0, None, None
    for name, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
        os.set_blocking(stream.fileno(), False)
        selector.register(stream, selectors.EVENT_READ, name)
    try:
        while selector.get_map() or process.poll() is None:
            now = time.monotonic()
            if stop_reason is None and now - started >= timeout:
                stop_reason, killed_at = "TIMEOUT", now
                kill_group(process)
            if killed_at is not None and now - killed_at > 2:
                break
            for key, _ in selector.select(0.05):
                chunk = os.read(key.fd, 16384)
                if not chunk:
                    selector.unregister(key.fileobj)
                    key.fileobj.close()
                    continue
                total_seen += len(chunk)
                remaining = OUTPUT_LIMIT - sum(len(value) for value in buffers.values())
                buffers[key.data].extend(chunk[:max(0, remaining)])
                if total_seen > OUTPUT_LIMIT and stop_reason is None:
                    stop_reason, killed_at = "OUTPUT_LIMIT", time.monotonic()
                    kill_group(process)
        process.wait(timeout=2)
    finally:
        kill_group(process)
        selector.close()
        for stream in (process.stdout, process.stderr):
            if not stream.closed:
                stream.close()
        if process.poll() is None:
            process.wait(timeout=2)
    output = {name: buffer.decode("utf-8", errors="replace") for name, buffer in buffers.items()}
    secret = environment.get("APPTAINERENV_EVO_LLM_API_KEY")
    if secret:
        output = {name: value.replace(secret, "[redacted]") for name, value in output.items()}
    return {"ok": stop_reason is None and process.returncode == 0,
            "status": stop_reason or ("OK" if process.returncode == 0 else "FAILED"),
            "exit_code": process.returncode, "elapsed_seconds": round(time.monotonic() - started, 3),
            **output, "truncated": total_seen > OUTPUT_LIMIT}


def execute(case_file: Path, *, real: bool, provider: str = "deepseek",
            agent_version: str = "v1", budget_profile: str = "legacy", reflection: bool = False,
            cache_layout: bool = True) -> dict:
    validate_startup(provider, agent_version, budget_profile, reflection, cache_layout)
    snapshot, role, scope = read_case(case_file, real)
    if budget_profile == "reviewer-repair-v4" and role != "reviewer":
        raise ValueError("Reviewer repair v4 is restricted to reviewer tasks.")
    environment = launcher_environment(real, provider)
    image = _inside_root({"legacy": IMAGE, "paired-v2": V2_IMAGE, "repair-v2": REPAIR_IMAGE,
                          "experiment-v3": V3_IMAGE, "experiment-v4": V4_IMAGE,
                          "reviewer-repair-v4": V4_REVIEWER_REPAIR_IMAGE,
                          "application-v4": APPLICATION_V4_IMAGE,
                          "application-repair-v4": APPLICATION_REPAIR_V4_IMAGE, "research-recovery-v42": RESEARCH_RECOVERY_V42_IMAGE}[budget_profile])
    if not image.is_file():
        raise ValueError("The fixed Role B image is not installed.")
    scope_key = hashlib.sha256(scope.encode("utf-8")).hexdigest()[:24]
    role_root = SANDBOX_ROOT / "role-b" / role / scope_key if budget_profile == "legacy" else (
        SANDBOX_ROOT / {"paired-v2": "role-b-paired-v2", "repair-v2": "role-b-repair-v2",
                        "experiment-v3": "role-b-experiment-v3", "experiment-v4": "role-b-experiment-v4",
                        "reviewer-repair-v4": "role-b-reviewer-repair-v4",
                        "application-v4": "role-b-application-v4",
                        "application-repair-v4": "role-b-application-repair-v4", "research-recovery-v42": "role-b-research-recovery-v42"}[budget_profile]
        / agent_version / provider / role / scope_key)
    work = _inside_root(role_root / "work")
    inputs = _inside_root(role_root / "inputs" / uuid.uuid4().hex)
    control = _inside_root(SANDBOX_ROOT / "role-b-control" if budget_profile == "legacy" else (
        SANDBOX_ROOT / "role-b-v2-control" / provider if budget_profile == "paired-v2" else
        SANDBOX_ROOT / {"repair-v2": "role-b-v2-repair-control", "experiment-v3": "role-b-v3-control",
                        "experiment-v4": "role-b-v4-control",
                        "reviewer-repair-v4": "role-b-v4-reviewer-repair-control",
                        "application-v4": "role-b-application-v4-control",
                        "application-repair-v4": "role-b-application-repair-v4-control", "research-recovery-v42": "role-b-research-recovery-v42-control"}[budget_profile]))
    for directory in (work, inputs, *((control,) if real else ())):
        directory.mkdir(mode=0o700, parents=True, exist_ok=directory != inputs)
        directory.chmod(0o700)
    (inputs / "case.json").write_text(json.dumps(snapshot, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    command = ["/usr/bin/apptainer", "exec", "--containall", "--cleanenv", "--no-eval",
               "--no-home", "--no-mount", "home,cwd,hostfs,bind-paths", "--pwd", "/work",
               "--bind", f"{inputs}:/input:ro", "--bind", f"{work}:/work:rw",
               "--bind", "/sys/fs/cgroup:/sys/fs/cgroup:ro", "--cpus", "1",
               "--memory", "512M", "--memory-swap", "512M", "--pids-limit", "64"]
    if real:
        command.extend(["--bind", f"{control}:/control:rw",
                        "--bind", "/etc/resolv.conf:/etc/resolv.conf:ro"])
    else:
        command.extend(["--net", "--network", "none"])
    command.extend([str(image), "python", "-I", "-m", "evo_ma.role_b", "--case", "/input/case.json",
                    "--real" if real else "--mock"])
    if budget_profile != "legacy":
        command.extend(["--provider", provider, "--agent-version", agent_version,
                        "--budget-profile", budget_profile])
    if reflection:
        command.append("--reflect")
    if budget_profile in {"experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42"} and agent_version == "v4":
        command.extend(["--cache-layout", "on" if cache_layout else "off"])
    # Two author attempts, each with at most one critic correction: six HTTP attempts.
    worker_timeout = (380.0 if budget_profile == "research-recovery-v42" else
                      REPAIR_TIMEOUT if budget_profile in {"repair-v2", "experiment-v3", "experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4"} else TIMEOUT)
    result = capture_bounded(command, environment, timeout=worker_timeout) if budget_profile in {"repair-v2", "experiment-v3", "experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42"} else (
        capture_bounded(command, environment))
    if budget_profile in {"experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42"}:
        result["cache_layout"] = cache_layout if agent_version == "v4" else None
        result["cache_usage"] = []
        for line in result.get("stderr", "").splitlines():
            try:
                event = json.loads(line)
            except (ValueError, TypeError):
                continue
            if isinstance(event, dict) and event.get("event") == "provider_cache_usage" and isinstance(event.get("cache_usage"), list):
                result["cache_usage"] = event["cache_usage"]
    result.update({"role": role, "scope_id": scope, "network": "model-network" if real else "none",
                   "provider": provider, "agent_version": agent_version, "budget_profile": budget_profile,
                   "work_directory": str(work), "input_directory": str(inputs),
                   "limits": {"cpus": 1, "memory_bytes": 536870912, "pids": 64,
                              "timeout_seconds": worker_timeout, "output_bytes": OUTPUT_LIMIT}})
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--real", action="store_true")
    parser.add_argument("--provider", choices=(*PROVIDERS, "hkgai"))
    parser.add_argument("--output", type=Path, help="Fresh course step output directory.")
    parser.add_argument("--agent-version", choices=AGENT_VERSIONS, default="v1")
    parser.add_argument("--budget-profile", choices=BUDGET_PROFILES, default="legacy")
    parser.add_argument("--reflect", action="store_true", help="Trusted v3 learning-phase reflection only.")
    parser.add_argument("--cache-layout", choices=("on", "off"), default="on",
                        help="Trusted v4 prompt-layout ablation; case JSON cannot change it.")
    args = parser.parse_args(argv)
    if args.real and args.provider in {None, "hkgai"} and args.budget_profile == "legacy":
        if os.environ.get("EVO_LLM_CREDENTIAL_PROVIDER") != "hkgai":
            print(json.dumps({"ok":False, "status":"CREDENTIAL_MISMATCH",
                "message":"Use Invoke-CourseRoleB.ps1 or Invoke-RoleBWithKey.ps1 with the hkgai credential."}))
            return 1
        from course_trial import main as course_step
        output = args.output or Path.cwd() / "runtime_data" / "course" / uuid.uuid4().hex
        return course_step(["--packet", str(args.case), "--output", str(output)])
    args.provider = args.provider or "deepseek"
    try:
        result = execute(args.case, real=args.real, provider=args.provider,
                         agent_version=args.agent_version, budget_profile=args.budget_profile, reflection=args.reflect,
                         cache_layout=args.cache_layout == "on")
    except CredentialSourceError as error:
        result = {"ok": False, "status": "CREDENTIAL_MISMATCH", "message": str(error)}
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.SubprocessError):
        # Input/OS exceptions can include user data. Do not echo them or secrets.
        result = {"ok": False, "status": "LAUNCH_ERROR", "message": "Role B launch failed input, credential, image, or environment validation."}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
