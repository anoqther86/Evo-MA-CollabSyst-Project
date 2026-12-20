"""Private Unix socket bridge to a verified, network-isolated Apptainer Python runner."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import selectors
import signal
import socket
import stat
import struct
import subprocess
import tempfile
import time

from .shared_acceptance import MANIFEST
from evo_ma.contracts import ROLES

# Both trusted sources travel inside the attested driver. The candidate snapshot
# never supplies the parser used to interpret its command-line help.
SHARED_DRIVER = "\n".join(Path(__file__).with_name(name).read_text(encoding='utf-8')
                          for name in ('cli_usage.py','shared_probe.py'))


MAX_FILES = 16
MAX_FILE_BYTES = 1024 * 1024
MAX_SOURCE_BYTES = 4 * MAX_FILE_BYTES
MAX_MESSAGE = 6 * MAX_FILE_BYTES
MAX_OUTPUT = 32 * 1024
BROWSER_PIDS = 128
BROWSER_SOURCES = {name:Path(__file__).with_name(name).read_bytes()
                   for name in ("workflow_probe.py","workflow_surface.py","cli_usage.py")}


def process_limit(action, entry, files):
    if (action=="code.run" and entry=="workflow_probe.py" and
            all(files.get(name)==trusted for name,trusted in BROWSER_SOURCES.items())):
        return BROWSER_PIDS
    return 64


def entry_arguments(values):
    if (not isinstance(values, list) or len(values) > 32
            or any(not isinstance(value, str) or "\x00" in value or len(value.encode("utf-8")) > 1024
                   for value in values)):
        raise ValueError("Provide at most 32 text arguments of up to 1024 bytes for the Python entry.")
    return values


def _send(stream, message):
    wire = json.dumps(message, separators=(",", ":")).encode() + b"\n"
    if len(wire) > MAX_MESSAGE:
        raise ValueError("Runner message exceeds limit.")
    stream.write(wire)
    stream.flush()


def _read(stream):
    wire = stream.readline(MAX_MESSAGE + 1)
    if len(wire) > MAX_MESSAGE or not wire.endswith(b"\n"):
        raise ValueError("Incomplete or oversized runner message.")
    message = json.loads(wire)
    if not isinstance(message, dict):
        raise ValueError("Invalid runner message.")
    return message


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _private_socket(path, *, create=False):
    if not path.is_absolute() or path.parent.resolve() != path.parent:
        raise ValueError("Use an absolute path inside a private socket directory.")
    if create:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    parent = path.parent.stat()
    if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
        raise ValueError("Socket directory must be private to the current user.")
    if not create:
        record = path.lstat()
        if not stat.S_ISSOCK(record.st_mode) or record.st_uid != os.getuid() or record.st_mode & 0o077:
            raise ValueError("Runner socket is not owned privately by this account.")


def _same_user(sock):
    _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != os.getuid():
        raise PermissionError("Runner peer must be the same user.")


class VerifiedCodeRunner:
    """Gateway adapter. Source bytes come only from the gateway's pinned snapshot."""

    supports_shared_probe = True

    def __init__(self, path):
        self.path = Path(path)
        self.isolation_verified = False
        self.verification_id = None

    @classmethod
    def connect(cls, path):
        runner = cls(path)
        try:
            reply = runner._exchange({"action": "hello"}, 5)
            identity = reply.get("verification_id")
            if reply.get("verified") is not True or not isinstance(identity, str) or len(identity) != 64:
                raise ValueError("Invalid runner attestation.")
        except (OSError, ValueError, AttributeError) as exc:
            raise ValueError("Cannot connect to verified Linux code runner.") from exc
        runner.verification_id = identity
        runner.isolation_verified = True
        runner.work_order_execution = reply.get("work_order_execution") is True
        runner.supports_entry_arguments = reply.get("entry_arguments") is True
        return runner

    def _exchange(self, payload, timeout):
        _private_socket(self.path)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(self.path))
            _same_user(sock)
            with sock.makefile("rwb") as stream:
                _send(stream, payload)
                return _read(stream)

    def run_snapshot(self, request, files, *, check_shared=False):
        from evo_ma.contracts import ErrorInfo, ToolResult

        start = time.monotonic()
        timeout = request.arguments.get("timeout_s", 60)
        payload = {"action": request.tool_name, "verification_id": self.verification_id,
                   "request_id": request.request_id, "role": request.caller, "timeout": timeout,
                   "entry": request.arguments.get("entry"), "check_shared":check_shared,
                   "files": {name: base64.b64encode(data).decode() for name, data in files.items()}}
        if request.tool_name == "code.run" and "args" in request.arguments:
            payload["args"] = entry_arguments(request.arguments["args"])
        try:
            reply = self._exchange(payload, timeout + 10)
            if reply.get("verification_id") != self.verification_id or reply.get("request_id") != request.request_id:
                raise ValueError("Runner identity changed.")
            code = reply.get("error")
            if code not in (None, "TIMEOUT", "TOOL_ERROR"):
                raise ValueError("Malformed runner result.")
            error = ErrorInfo(code=code, message=reply["message"]) if code else None
            return ToolResult(request_id=request.request_id, ok=error is None, error=error, data=reply["data"],
                              truncated=reply.get("truncated", False), elapsed_ms=(time.monotonic()-start)*1000)
        except (KeyError, OSError, ValueError):
            return ToolResult(request_id=request.request_id, ok=False,
                              error=ErrorInfo(code="SANDBOX_UNAVAILABLE", message="Verified runner unavailable."))


def _read_suite(directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Select a regular directory of trusted unittest files.")
    suite = {}
    for child in sorted(directory.glob("test*.py")):
        if child.is_symlink() or not child.is_file() or child.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("Invalid trusted unittest file.")
        suite[child.name] = child.read_bytes()
    if not suite or len(suite) > MAX_FILES:
        raise ValueError("Expected between one and sixteen trusted unittest modules.")
    return suite


def _sources(raw):
    if not isinstance(raw, dict) or not 1 <= len(raw) <= MAX_FILES:
        raise ValueError("Invalid number of source files.")
    files = {}
    for name, value in raw.items():
        path = PurePosixPath(name)
        if (not name or name != path.as_posix() or path.is_absolute() or not path.parts or ".." in path.parts
                or "\\" in name or ":" in name or "\0" in name or len(name) > 512):
            raise ValueError("Invalid snapshot filename.")
        data = base64.b64decode(value, validate=True)
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("Source file exceeds limit.")
        files[name] = data
    if sum(map(len, files.values())) > MAX_SOURCE_BYTES:
        raise ValueError("Source snapshot exceeds limit.")
    return files


PROBE = """
import json, os, socket, sys
from pathlib import Path
relative = next(row.split(':', 2)[2] for row in Path('/proc/self/cgroup').read_text().splitlines() if row.startswith('0::'))
group = Path('/sys/fs/cgroup') / relative.lstrip('/')
values = {key: (group / key).read_text().strip() for key in ('memory.max','memory.swap.max','pids.max','cpu.max')}
quota, period = values['cpu.max'].split()
assert int(quota) <= int(period) and int(values['memory.max']) <= 536870912 and int(values['pids.max']) <= int(sys.argv[4])
assert values['memory.swap.max'] == '0' and os.statvfs('/sys/fs/cgroup').f_flag & os.ST_RDONLY
assert set(name for i,name in socket.if_nameindex()) <= {'lo'}
assert all(os.readlink('/proc/self/ns/'+n) != value for n,value in zip(('net','pid'),sys.argv[1:3]))
assert not Path(sys.argv[3]).exists() and not any(k.startswith(('EVO_', 'HKGAI_', 'OPENAI_', 'DEEPSEEK_')) for k in os.environ)
print('VERIFIED')
"""

DRIVER = """
import importlib.util, json, os, resource, runpy, sys, unittest
from pathlib import Path
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
resource.setrlimit(resource.RLIMIT_FSIZE, (8*1024**2, 8*1024**2))
root = Path('/candidate')
action, *args = sys.argv[1:]
if action == 'member.run':
    # Inside the existing isolated container only. The verified host mount
    # remains read-only. Give each invocation its own unpacked delivery just
    # as the guide runner does, so relative state and adjacent data agree.
    import shutil, tempfile
    work = Path(tempfile.mkdtemp(prefix='member-',dir='/tmp')) / 'delivery'
    shutil.copytree(root, work, copy_function=shutil.copyfile)
    os.chdir(work)
    root = work
    action = 'code.run'
sys.path.append(str(root))
if action == 'code.run':
    entry = root / args[0]
    sys.argv = [str(entry), *args[1:]]
    sys.path.insert(0, str(entry.parent))
    runpy.run_path(str(entry), run_name='__main__')
else:
    marker = args.pop(0)
    sys.argv = [sys.argv[0]]
    suites = unittest.TestSuite()
    trusted = {}
    class AssertionResult(unittest.TextTestResult):
        def capture(self, test, err):
            if not isinstance(err[1], AssertionError) or len(self.details) >= 8:
                return
            case = getattr(test, 'test_case', test)
            info = trusted.get(type(case).__module__)
            if info is None:
                return
            label, path, source = info
            check = ''
            tb = err[2]
            while tb:
                if tb.tb_frame.f_code.co_filename == str(path) and 1 <= tb.tb_lineno <= len(source):
                    check = source[tb.tb_lineno - 1].strip()[:280]
                tb = tb.tb_next
            test_id = label+'::'+type(case).__qualname__+'.'+case._testMethodName
            if check and len(test_id) <= 220:
                assertion = ' '.join(str(err[1]).split())[:360] or 'AssertionError'
                self.details.append((test, {'test':test_id, 'assertion':assertion, 'check':check}))

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.details = []

        def addFailure(self, test, err):
            super().addFailure(test, err)
            self.capture(test, err)

        def addSubTest(self, test, subtest, err):
            super().addSubTest(test, subtest, err)
            if err is not None and issubclass(err[0], test.failureException):
                self.capture(subtest, err)

    for suite_index, folder in enumerate(args):
        for index, path in enumerate(sorted(Path(folder).glob('test*.py'))):
            name = 'trusted_%s_%s' % (suite_index,index)
            trusted[name] = (Path(folder).name+'/'+path.name, path, path.read_text(encoding='utf-8-sig').splitlines())
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            try:
                spec.loader.exec_module(module)
                suites.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
            except Exception as exc:
                def failed_import(error=exc):
                    raise error
                suites.addTest(unittest.FunctionTestCase(failed_import, description='Could not import '+path.name))
    result = unittest.TextTestRunner(verbosity=2, resultclass=AssertionResult).run(suites)
    passed = result.wasSuccessful() and result.testsRun > 0 and not result.skipped and not result.expectedFailures
    failures = {id(test) for test, trace in result.failures}
    rows = [row for test, row in result.details if id(test) in failures]
    print(marker+json.dumps({'tests_run':result.testsRun,'passed':bool(passed),'assertion_failures':rows}), flush=True)
    sys.exit(0 if passed else 1)
"""


def _container(image, bindings, program, args, timeout, pids=64):
    import pwd

    account = pwd.getpwuid(os.getuid())
    runtime = f"/run/user/{os.getuid()}"
    env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
           "HOME": account.pw_dir, "USER": account.pw_name, "LOGNAME": account.pw_name,
           "XDG_RUNTIME_DIR": runtime, "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus", "LANG": "C.UTF-8"}
    command = ["/usr/bin/apptainer", "exec", "--containall", "--cleanenv", "--no-eval", "--no-home",
               "--no-mount", "home,cwd,hostfs,bind-paths", "--net", "--network", "none",
               "--bind", "/sys/fs/cgroup:/sys/fs/cgroup:ro", "--cpus", "1", "--memory", "512M",
               "--memory-swap", "512M", "--pids-limit", str(pids)]
    for host, guest in bindings:
        command.extend(["--bind", f"{host}:{guest}:ro"])
    command.extend(["--pwd", "/candidate" if bindings else "/tmp", str(image), "python", "-I", "-B", "-c", program, *args])
    process = subprocess.Popen(command, cwd="/", env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + timeout
    output = bytearray()
    status = None
    try:
        with selectors.DefaultSelector() as selector, process.stdout as pipe:
            selector.register(pipe, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    status = "timeout"
                    break
                chunk = os.read(pipe.fileno(), 4096)
                if not chunk:
                    break
                output.extend(chunk)
                if len(output) > MAX_OUTPUT:
                    status = "output_limit"
                    break
            if status is None:
                try:
                    process.wait(timeout=max(0, deadline-time.monotonic()))
                except subprocess.TimeoutExpired:
                    status = "timeout"
    finally:
        if process.poll() is None or status:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait()
    return process.returncode, output[:MAX_OUTPUT].decode("utf-8", "replace"), status


def _stage(root, files):
    root.mkdir()
    for name, data in files.items():
        dest = root / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def verified_assertion_failures(data):
    """Accept bounded assertion records attributable to a named, pinned suite."""
    if (data.get("passed") is not False or type(data.get("exit_code")) is not int or data["exit_code"] != 1
            or type(data.get("tests_run")) is not int
            or data["tests_run"] <= 0 or not isinstance(data.get("suite_hashes"), dict)):
        return []
    rows = data.get("assertion_failures")
    if not isinstance(rows, list) or len(rows) > 8:
        return []
    bounds = {"test": 220, "assertion": 360, "check": 280}
    for row in rows:
        if (not isinstance(row, dict) or set(row) != bounds.keys() or any(
                not isinstance(row[key], str) or not row[key].strip() or len(row[key]) > limit
                for key, limit in bounds.items())):
            return []
        suite, sep, case = row["test"].partition("::")
        digest = data["suite_hashes"].get(suite)
        if (not sep or not case or not isinstance(digest, str) or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)):
            return []
    return rows


class Sandbox:
    def __init__(self, image, public, review):
        self.image = image.resolve(strict=True)
        self.image_record = self.image.stat()
        self.suites = {"public": _read_suite(public)}
        if review:
            self.suites["review"] = _read_suite(review)
        self.hashes = {f"{group}/{name}": _digest(data) for group, files in self.suites.items()
                       for name, data in files.items()}
        self.check_lines = {
            f"{group}/{name}": {line.strip()[:280] for line in raw.decode("utf-8-sig").splitlines()}
            for group, files in self.suites.items() for name, raw in files.items()
        }
        with tempfile.NamedTemporaryFile(dir="/tmp") as canary:
            namespaces = [os.readlink("/proc/self/ns/" + n) for n in ("net", "pid")]
            for pids in (64,BROWSER_PIDS):
                code, output, status = _container(self.image, [], PROBE, [*namespaces, canary.name,str(pids)], 30,pids)
                if code or status or "VERIFIED" not in output.splitlines():
                    raise ValueError(f"Code runner isolation verification failed: {output[-1200:]}")
        with self.image.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        self.identity = _digest(json.dumps([digest,self.hashes,PROBE,DRIVER,SHARED_DRIVER,BROWSER_PIDS,
            {n:_digest(b) for n,b in BROWSER_SOURCES.items()}],sort_keys=True).encode())

    def _image_unchanged(self):
        current = self.image.stat()
        return (os.path.samestat(current, self.image_record) and current.st_size == self.image_record.st_size
                and current.st_ctime_ns == self.image_record.st_ctime_ns)

    def handle(self, message):
        if message.get("action") == "hello":
            return {"verified": self._image_unchanged(), "verification_id": self.identity,
                    "suite_hashes": self.hashes, "work_order_execution": True, "entry_arguments": True}
        receipt = {"request_id": message.get("request_id"), "verification_id": self.identity, "data": {}}
        try:
            role, action, timeout = message["role"], message["action"], message["timeout"]
            # Teacher-named members receive the public suite on a granted work order.
            # The legacy review suite remains confined to its authenticated channel.
            native = isinstance(role, str) and re.fullmatch(r"member:[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", role)
            if (message.get("verification_id") != self.identity or (role not in ROLES and not native)
                    or action not in ("code.test", "code.run")
                    or type(timeout) is not int or not 1 <= timeout <= 120):
                raise ValueError("Invalid execution request.")
            if not self._image_unchanged():
                raise ValueError("The verified execution image changed.")
            files = _sources(message["files"])
            with tempfile.TemporaryDirectory(dir="/tmp", prefix="evo-code-") as tmp:
                root = Path(tmp)
                source = root / "candidate"
                _stage(source, files)
                bindings = [(source, "/candidate")]
                # The client cannot request the internal driver mode directly.
                args = ["member.run" if native and action=="code.run" else action]
                if action == "code.run":
                    entry = message["entry"]
                    if entry not in files or not entry.endswith(".py"):
                        raise ValueError("Expected a pinned Python entry.")
                    args.append(entry)
                    args.extend(entry_arguments(message.get("args", [])))
                else:
                    marker = "RUNNER_RESULT_" + secrets.token_hex(16) + " "
                    args.append(marker)
                    hashes = {}
                    for group, suite in self.suites.items():
                        if group == "review" and role != "reviewer":
                            continue
                        _stage(root / group, suite)
                        bindings.append((root / group, "/" + group))
                        args.append("/" + group)
                        hashes.update({f"{group}/{name}": self.hashes[f"{group}/{name}"] for name in suite})
                    receipt["data"]["suite_hashes"] = hashes
                started = time.monotonic()
                pids=process_limit(action,message.get("entry"),files)
                code, output, status = _container(self.image, bindings, DRIVER, args, timeout,pids)
                receipt["data"]["pids_limit"]=pids
                mode = message.get('check_shared')
                if action == 'code.test' and (mode or MANIFEST in files):
                    mode = 'exclusive' if mode is True else mode or 'declared'
                    if mode not in {'exclusive','independent_updates','interval','interval_release','calendar_interval',
                                    'calendar_interval_release','declared'}:
                        raise ValueError('Unknown shared operation invariant.')
                    proof = {'status':'inconclusive','reason':'No time remained for the shared-state check.'}
                    remaining = timeout - (time.monotonic() - started)
                    if not status and remaining >= 1:
                        rc, report, stop = _container(self.image, [(source,'/candidate')], SHARED_DRIVER, [mode], remaining)
                        if rc == 0 and not stop:
                            proof = json.loads(report)
                        elif stop or rc:
                            proof = {'status':'inconclusive','reason':'The isolated two-client probe did not finish.'}
                    proof['file_hashes'] = {name:_digest(data) for name,data in files.items()}
                    receipt['data']['shared_contention'] = proof
                if not self._image_unchanged():
                    raise ValueError("The verified execution image changed.")
            receipt["data"].update(exit_code=code, output=output)
            if status:
                receipt.update(error="TIMEOUT" if status == "timeout" else "TOOL_ERROR",
                               message="Runner deadline exceeded." if status == "timeout" else "Output limit exceeded.",
                               truncated=status == "output_limit")
            if action == "code.test":
                count, passed = 0, False
                lines = output.rstrip().splitlines()
                if not status and lines and lines[-1].startswith(marker):
                    record = json.loads(lines[-1][len(marker):])
                    count = record["tests_run"]
                    passed = code == 0 and type(count) is int and count > 0 and record["passed"] is True
                    receipt["data"]["output"] = "\n".join(lines[:-1])
                if (proof := receipt['data'].get('shared_contention')) and proof.get('status') != 'passed':
                    passed = False
                    receipt['data']['exit_code'] = 1
                receipt["data"].update(tests_run=count, passed=passed)
                if not status and count and not passed:
                    rows = verified_assertion_failures({**receipt["data"], "assertion_failures":record.get("assertion_failures")})
                    # The source of each observed assertion must be a literal line of the startup suite.
                    if rows and all(row["check"] in self.check_lines[row["test"].partition("::")[0]] for row in rows):
                        receipt["data"]["assertion_failures"] = rows
                if count == 0 and code == 0 and not status:
                    receipt.update(error="TOOL_ERROR", message="No verified test result returned.")
            return receipt
        except (ValueError, OSError, KeyError, TypeError):
            receipt.update(error="TOOL_ERROR", message="Invalid snapshot or unavailable test execution.")
            return receipt


def serve(path, sandbox):
    _private_socket(path, create=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(path))
        try:
            path.chmod(0o600)
            server.listen(8)
            print("Verified code runner ready", flush=True)
            while True:
                connection, _ = server.accept()
                with connection:
                    try:
                        _same_user(connection)
                        connection.settimeout(10)
                        with connection.makefile("rwb") as stream:
                            _send(stream, sandbox.handle(_read(stream)))
                    except (ValueError, OSError, RecursionError):
                        continue
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["serve"])
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--public-tests", required=True, type=Path)
    parser.add_argument("--review-tests", type=Path)
    options = parser.parse_args()
    serve(options.socket, Sandbox(options.image, options.public_tests, options.review_tests))
