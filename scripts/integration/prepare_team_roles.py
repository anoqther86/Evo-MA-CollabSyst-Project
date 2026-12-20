"""Prepare and verify an allocation-local Apptainer launcher for four installed fixed roles."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import sysconfig
import tempfile


ROLES = ("coordinator", "researcher", "coder", "reviewer")
HKUST_APPTAINER = "/cm/local/apps/apptainer/current/bin/apptainer"


def _rootfs(image, base):
    for path in (
        "usr/bin", "usr/lib", "usr/lib64", "etc", "proc", "sys", "dev", "tmp", "var/tmp", "run", "work",
        "runtime", "pkg", "deps", "probe", str(base).lstrip("/"), ".singularity.d/actions", ".singularity.d/env",
    ):
        (image / path).mkdir(parents=True, exist_ok=True)
    for name in ("bin", "lib", "lib64"):
        (image / name).symlink_to("usr/" + name)
    for name in ("passwd", "group", "nsswitch.conf", "hosts", "resolv.conf", "localtime"):
        (image / "etc" / name).touch()
    (image / "etc/passwd").write_text(f"worker:x:{os.getuid()}:{os.getgid()}:worker:/work:/bin/sh\n")
    (image / "etc/group").write_text(f"worker:x:{os.getgid()}:\n")
    action = image / ".singularity.d/actions/exec"
    action.write_text('#!/bin/sh\nexec "$@"\n')
    action.chmod(0o555)


def _prepare(root, repo, apptainer, *, native_only=False):
    source = repo / "src"
    base = Path(sys.base_prefix).resolve()
    deps = Path(sysconfig.get_path("purelib")).resolve()
    if not (source / "evo_ma/integration/native_io.py").is_file() or not (deps / "pydantic").is_dir():
        raise ValueError("Use the project checkout and its installed Python 3.11 dependency environment")
    system = [(Path(p), p) for p in ("/usr/bin", "/usr/lib", "/usr/lib64") if Path(p).is_dir()]
    mounts = [*system, (base, str(base)), (source, "/pkg"), (deps, "/deps")]
    if any(repo.is_relative_to(host) or root.is_relative_to(host) or Path.home().is_relative_to(host)
           for host, _ in mounts):
        raise ValueError("Read-only mounts must exclude the checkout root, runtime directory and host home")
    if root.is_relative_to(repo) or any(any(c in str(p) for c in ":,\r\n") for p in [root, *[h for h, _ in mounts]]):
        raise ValueError("Use a fresh runtime outside the checkout and paths supported by Apptainer bind syntax")
    root.mkdir(mode=0o700)
    image = root / "rootfs"
    _rootfs(image, base)
    subprocess.run([str(Path(sys.executable).resolve()), "-IB", "-m", "venv", "--without-pip",
                    str(root / "venv")], check=True)
    site, = (root / "venv/lib").glob("python*/site-packages")
    (site / "worker.pth").write_text("/pkg\n/deps\n")
    host_only = root / "controller-only"
    host_only.write_text("host-only probe marker\n")
    home = root / "launch-home"
    home.mkdir()
    common = [
        "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LANG=C", f"HOME={home}", f"APPTAINER_CACHEDIR={home}/cache",
        str(apptainer), "exec", "--userns", "--containall", "--cleanenv", "--no-home", "--net", "--network", "none",
        "--no-mount", "home,cwd,hostfs,bind-paths,sys", "--pwd", "/work",
    ]
    for host, target in [*mounts, (root / "venv", "/runtime")]:
        common.extend(["--bind", f"{host}:{target}:ro"])
    _write_native(root, common, image)
    if native_only:
        return
    private = root / "private"
    private.mkdir()
    team_key = hashlib.sha256(b"role-preflight").hexdigest()
    other_key = hashlib.sha256(b"role-preflight-other").hexdigest()
    for key in (team_key, other_key):
        for role in ROLES:
            space = private / key / role
            space.mkdir(mode=0o700, parents=True)
            (space / f"sentinel-{role}").write_text(f"{key}-{role}\n")
            (space / f"group-{key}").touch()
    probe = root / "probe-files"
    probe.mkdir()
    shutil.copyfile(Path(__file__).with_name("check_role_space.py"), probe / "check.py")
    (probe / "expected.json").write_text(json.dumps({
        "host_canary": str(host_only), "host_spaces": str(private / team_key),
        "team_key": team_key, "other_key": other_key, "other_spaces": str(private / other_key),
        "host_ns": {name: os.readlink(f"/proc/self/ns/{name}") for name in ("pid", "net", "mnt")},
    }))
    for name, is_probe in (("fixed-role.candidate", False), ("space-probe", True)):
        command = list(common)
        if is_probe:
            command.extend(["--bind", f"{probe}:/probe:ro"])
        program = '/probe/check.py "$1"' if is_probe else '-m evo_ma.role_worker --team-role "$1"'
        selection = 'case "$1" in coordinator|researcher|coder|reviewer) ;; *) exit 2 ;; esac'
        launcher = root / name
        launcher.write_text(
            '#!/bin/sh\nset -eu\numask 077\n[ "$#" -eq 1 ] || exit 2\n' + selection +
            '\nkey=${EVO_TEAM_WORKSPACE_ID:?}\n[ "${#key}" -eq 64 ] || exit 2\n' +
            'case "$key" in *[!0-9a-f]*) exit 2 ;; esac\n' +
            'space=' + shlex.quote(str(private)) + '/"$key"/"$1"\nmkdir -p -- "$space"\nexec ' +
            shlex.join(command) + ' --bind "$space":/work:rw ' +
            shlex.quote(str(image)) + " /runtime/bin/python -IB " + program + "\n"
        )
        launcher.chmod(0o500)


def _write_native(root, common, image):
    native = root / "native-tools"
    native.write_text(
        '#!/bin/sh\nset -eu\numask 077\n[ "$#" -eq 0 ] || exit 2\n'
        'key=${EVO_TEAM_WORKSPACE_ID:?}\n[ "${#key}" -eq 64 ] || exit 2\n'
        'case "$key" in *[!0-9a-f]*) exit 2 ;; esac\n'
        'space=' + shlex.quote(str(root / "native-private")) + '/"$key"\nmkdir -p -- "$space"\nexec ' +
        shlex.join(common) + ' --bind "$space":/work:rw ' +
        shlex.quote(str(image)) + " /runtime/bin/python -IB -m evo_ma.integration.native_io\n"
    )
    native.chmod(0o500)


def _check_native(root, actor_ids):
    launcher = root / "native-tools"
    spaces = []
    namespaces = {n: os.readlink(f"/proc/self/ns/{n}") for n in ("net", "pid", "mnt")}
    for actor_id in actor_ids:
        actor = "native-probe-" + actor_id
        env = {"PATH":"/usr/bin:/bin", "LANG":"C", "EVO_TEAM_WORKSPACE_ID":hashlib.sha256(actor.encode()).hexdigest()}
        def request(payload):
            p = subprocess.run([str(launcher)], env=env, input=json.dumps(payload).encode(),
                               cwd=root, capture_output=True, timeout=30, check=True)
            return json.loads(p.stdout)
        result = request({"op":"probe","controller_path":str(root/"controller-only")})
        spaces.append(result["private"] and namespaces.keys() <= result["ns"].keys()
                      and all(result["ns"][key] != namespaces[key] for key in namespaces)
                      and not result["markers"])
        request({"op":"write","name":actor,"text":"own marker"})
        read = request({"op":"read","name":actor})
        spaces[-1] = spaces[-1] and read["text"] == "own marker"
    return {"passed":all(spaces), "spaces":spaces, "sha256":hashlib.sha256(launcher.read_bytes()).hexdigest()}


def _check_space(root, role):
    env = {"PATH": "/usr/bin:/bin", "LANG": "C", "EVO_LLM_API_KEY": "synthetic-role-isolation-marker",
           "EVO_TEAM_WORKSPACE_ID": hashlib.sha256(b"role-preflight").hexdigest()}
    with (root / f"probe-{role}.stderr").open("wb") as errors:
        proc = subprocess.run([str(root / "space-probe"), role], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=errors, cwd=root, env=env, timeout=30)
    if not proc.stdout:
        return {"passed": False, "exit_code": proc.returncode}
    result = json.loads(proc.stdout)
    result["passed"] = proc.returncode == 0 and result.get("role") == role and result.get("passed") is True
    return result


def _check_channels(root, repo):
    # Use the operator-selected checkout and installed dependencies for the controller too.
    sys.path.insert(0, str(repo / "src"))
    from evo_ma.contracts import AgentContext, ModelResult, RoleExecutionRequest, TaskInput
    from evo_ma.integration.gateway import PhaseToolGateway
    from evo_ma.integration.role_process import FixedRoleBackend
    from evo_ma.integration.scenarios import build_scenario

    class LocalModel:
        def generate_json(self, messages, schema, budget):
            return ModelResult(ok=True, provider="hkgai", model="synthetic", usage={"calls": 1},
                               content={"kind": "accept", "task_id": task.task_id,
                                        "payload": {"reason": "Accept the local deployment probe."}})

    scenario = build_scenario("role-preflight")
    results = {}
    with tempfile.TemporaryDirectory(dir=root) as directory:
        gateway = PhaseToolGateway(Path(directory))
        backend = FixedRoleBackend(root / "fixed-role.candidate", LocalModel(), gateway)
        for actor in scenario["actors"]:
            role = actor["slot"]
            task = TaskInput(run_id="preflight", task_id=f"offer-{role}", assigned_agent=role,
                             scope_id=scenario["scope_id"], goal="Receive a local deployment probe.")
            request = RoleExecutionRequest(execution_id=f"fixed-{role}", task=task, mode="real",
                context=AgentContext(phase="offer", scenario={**scenario, **actor},
                                     remaining_budget={"steps_remaining": 2, "remaining_seconds": 30}))
            result = backend.run_role(request)
            results[role] = {
                "passed": bool(result.ok and result.execution_id == request.execution_id and result.reply.kind == "accept"),
                "kind": result.reply.kind if result.reply else None, "synthetic_model_calls": result.usage.calls,
                "error_code": result.error.code if result.error else None,
            }
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="Checkout providing the fixed role source")
    parser.add_argument("--runtime-dir", type=Path, required=True, help="New allocation-local runtime, outside the repo")
    parser.add_argument("--apptainer", type=Path, default=shutil.which("apptainer") or HKUST_APPTAINER)
    parser.add_argument("--native-only", action="store_true", help="Install and verify the instructor-actor tool runtime")
    parser.add_argument("--roster", type=Path, help="Verify one private workspace per instructor role")
    args = parser.parse_args()
    repo, root = args.repo.resolve(), args.runtime_dir.resolve()
    actor_ids = ROLES
    if args.roster:
        sys.path.insert(0, str(repo / "src"))
        from evo_ma.integration.roster_identity import read_roster
        actor_ids = [a["actor_id"] for a in read_roster(args.roster)]
    apptainer = Path(args.apptainer).absolute()
    if not apptainer.is_file() or not os.access(apptainer, os.X_OK) or sys.version_info[:2] != (3, 11):
        parser.error("Use the installed project Python 3.11 and an executable Apptainer on the allocated Linux node")
    os.umask(0o077)
    _prepare(root, repo, apptainer, native_only=args.native_only)
    native = _check_native(root, actor_ids)
    if args.roster:
        native["probed_actor_ids"] = actor_ids
    if args.native_only:
        report = {"passed":native["passed"], "host":os.uname().nodename, "model_network_calls":0, "native_tools":native}
        (root / "verification.json").write_text(json.dumps(report, indent=2)+"\n")
        if not report["passed"]:
            print("Instructor workspace verification failed. Inspect verification.json.", file=sys.stderr)
            return 1
        print(root / "native-tools")
        return 0
    spaces = {role: _check_space(root, role) for role in ROLES}
    channels = _check_channels(root, repo) if all(r["passed"] for r in spaces.values()) else {}
    passed = set(channels) == set(ROLES) and all(r["passed"] for r in channels.values()) and native["passed"]
    candidate = root / "fixed-role.candidate"
    report = {"passed": passed, "host": os.uname().nodename, "model_network_calls": 0,
              "launcher_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest(), "spaces": spaces,
              "channels": channels, "native_tools": native}
    (root / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    if not passed:
        print(f"Role verification failed. Inspect {root / 'verification.json'} and probe stderr.", file=sys.stderr)
        return 1
    launcher = root / "fixed-role"
    candidate.rename(launcher)
    print(launcher)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
