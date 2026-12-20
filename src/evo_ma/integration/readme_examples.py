"""Replay documented Python CLI examples in a temporary directory in the verified sandbox."""
from datetime import datetime, timedelta
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
from urllib.parse import urljoin, urlsplit


PYTHON = re.compile(r"^(?:\$\s+|>\s+)?(?:python(?:\d+(?:\.\d+)?)?|py(?:\s+-3)?)\s+(.+)$", re.I)
PLACEHOLDER = re.compile(r"<([\w-]+)>|\{([\w-]+)\}|\$\{([\w-]+)\}")
REJECTION = re.compile(r"(?:expect(?:ed)?\s+(?:a\s+)?(?:conflict|rejection|failure)|"
                       r"(?:should|will|must)\s+(?:be\s+)?(?:reject|fail|conflict)|"
                       r"(?:->|→)\s*(?:conflict|reject|error)|(?:expected\s+)?exit(?:s| code)?\s+[1-9]\b)", re.I)
DOMAIN_ERROR = re.compile(r"conflict|overlap|already|unavailable|denied|unknown|not found|invalid|reject|busy|"
                          r"refus|forbidden|not allowed|cannot|limit|not permitted|accepts no|not eligible|"
                          r"exceed|must be|no longer|not confirmed|not registered", re.I)
PARSER_ERROR = re.compile(r"(?:^|\n)usage:|invalid choice:|unrecognized arguments:|the following arguments are required:", re.I)
ASSERTION = re.compile(r"^#\s*expect(?:ed)?\s*:\s*([\[{].*)$", re.I)
EXIT_NOTE = re.compile(r"^#\s*(?:expect(?:ed)?\s*:?\s*)?exit(?:\s+code)?\s+(\d+)\b(.*)$", re.I)
STREAM_NOTE = re.compile(r'^[,\s]*(stdout|stderr)\s*[:=]?\s*(".*")\s*$', re.I)
RECIPE_START = re.compile(
    r"^(?:(?:a|an|another|second|next)\s+)?(?:standalone|independent|isolated|separate)\s+(?:worked\s+)?(?:example|recipe|walkthrough)\b|"
    r"^(?:(?:for|in) this (?:example|recipe|walkthrough),?\s+)?(?:start|begin|restart)\s+(?:with|from|using)\s+"
    r"(?:an?\s+)?(?:fresh|empty|new|clean)\s+(?:database|store|workspace|directory)\b|"
    r"^(?:[\w -]+\s+)?(?:example|recipe|walkthrough)\s*[(–—:-]\s*(?:an?\s+)?(?:fresh|empty|new|clean)\s+"
    r"(?:database|store|workspace|directory)\b", re.I)


_OUTCOME = re.compile(r"^\s*(?:observed|expected)(?:\s+(?:result|output)s?)?\s*:\s*(.+)$", re.I)
_EXIT = re.compile(r"\bexit(?:\s+code)?\s*[:=]?\s*\x60?(\d{1,3})\b\x60?", re.I)
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
_NUMBERED = re.compile(r"(?:^|[.;]\s+)(?:the\s+)?(" + "|".join(_ORDINALS) + r")\b", re.I)


def _block_notes(rows, note):
    """Bind explicit exit reports immediately following an unambiguous fenced recipe."""
    match = _OUTCOME.fullmatch(note)
    if not match or not rows or len(rows) > 48 or len(note) > 4096:
        return
    body = match[1]
    labels = list(_NUMBERED.finditer(body))
    if len(rows) == 1 and not labels:
        pairs = [(rows[0], body)]
    elif labels and labels[0].start() == 0:
        # A setup command can precede an explicitly counted sequence of one operation.
        count = re.match(r"(?:the )?first (two|three|four|five|six|seven|eight|nine) \w+s\b", body, re.I)
        if count:
            initial = ("two","three","four","five","six","seven","eight","nine").index(count[1].lower()) + 2
            total = initial + len(labels) - 1
            if (len(labels) < 2 or len(rows) < total or total > len(_ORDINALS)
                    or [m[1].lower() for m in labels[1:]] != list(_ORDINALS[initial:total])):
                return
            tail = rows[-total:]
            op = tail[0]["args"][:2]
            if (len(op) < 2 or op[1].startswith("-") or any(r["args"][:2] != op for r in tail)
                    or any(r["args"][:2] == op for r in rows[:-total])):
                return
            ends = [m.start() for m in labels[2:]] + [len(body)]
            pairs = [(row, body[m.end():end]) for row, m, end in zip(tail[initial:], labels[1:], ends)]
        else:
            if [m[1].lower() for m in labels] != list(_ORDINALS[:len(rows)]) or len(rows) != len(labels):
                return
            ends = [m.start() for m in labels[1:]] + [len(body)]
            pairs = [(row, body[m.end():end]) for row, m, end in zip(rows, labels, ends)]
    else:
        return
    for row, clause in pairs:
        if row["assertion"] or row["exit_note"] or row["expect_rejection"]:
            continue
        codes = _EXIT.findall(clause)
        if len(codes) != 1 or re.search(r"\b(?:not|never|unless|instead of)\s+(?:an?\s+)?exit\b", clause, re.I):
            continue
        # Check the stated output as well as its exit code when a full JSON value is provided.
        literal = re.findall(r"\x60([\[{][^\x60]+[}\]])\x60", clause)
        if len(literal) <= 1:
            row["exit_note"] = (codes[0], literal[0] if literal else "")
            row["prose_output"] = bool(literal)


def examples(text):
    """Keep examples in document order. Only explicit fresh recipes reset their state."""
    blocks = []
    group = []
    fence = None
    lines = text.splitlines()
    continuations={}
    for index, line in enumerate(lines):
        if index in continuations:
            continue
        last=index
        if PYTHON.match(line.strip()):
            # Join an unescaped end-of-line continuation only. The command is
            # still parsed as an argv vector and restricted to Python entries.
            while (last+1<len(lines) and line.endswith("\\") and not line.endswith("\\\\")
                   and " #" not in line and len(line)<8192 and last-index<32):
                tail=lines[last+1]
                if not tail.strip() or tail.lstrip().startswith(("#","\x60\x60\x60","~~~")) or PYTHON.match(tail.strip()):
                    break
                last+=1
                continuations[last]=True
                line=line[:-1]+tail
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            if fence and stripped.startswith(fence):
                after = next((s.strip() for s in lines[index+1:index+4] if s.strip()), "")
                _block_notes([r for r in group[-49:] if r["line"] > fence_line], after)
            elif not fence:
                fence_line = index + 1
            fence = None if fence else stripped[:3]
            continue
        marker = stripped.lstrip("#").strip()
        if group and (not fence or stripped.startswith("#")) and RECIPE_START.match(marker):
            blocks.append(group)
            group = []
        candidates = re.findall(r"`([^`]+)`", line) if not fence else []
        if not candidates or PYTHON.match(stripped):
            candidates = [stripped]
        for candidate in candidates:
            match = PYTHON.match(candidate.split(" #", 1)[0].strip())
            if not match:
                continue
            try:
                args = shlex.split(match[1])
            except ValueError:
                args = []
            if not args:
                if ".py" not in match[1]:
                    continue
            elif not args[0].lower().endswith(".py"):
                continue
            # Bracket groups describe optional syntax in usage synopses.
            synopsis = bool(re.search(r"\s\[[^\]]+\]|(?:^|\s)\.\.\.(?:\s|$)", match[1]))
            following = lines[last+1].strip() if last+1 < len(lines) else ""
            note = following if following.startswith(("#", "->","→")) and not following.startswith("##") else ""
            annotation = line[line.find(candidate)+len(candidate):] if candidate in line else ""
            expected = bool(REJECTION.search(note.split(";",1)[0]) or
                            re.match(r"^[^`]*?(?:→|->)\s*(?:conflict|reject|error)", annotation, re.I))
            expectation = ASSERTION.fullmatch(following)
            exit_note = EXIT_NOTE.fullmatch(following)
            if re.match(r"^#\s*(?:expect(?:ed)?\s*:?\s*)?(?:refused|denied|rejected)\b", following, re.I):
                expected = True
            group.append({"line":index+1,"command":candidate,"args":args,"synopsis":synopsis,
                          "expect_rejection":expected, "assertion":expectation[1] if expectation else None,
                          "exit_note":exit_note.groups() if exit_note else None})
    if group:
        blocks.append(group)
    return blocks


def printed_values(text):
    found = {}
    def visit(obj):
        if isinstance(obj, dict):
            for k, value in obj.items():
                if isinstance(value, dict):
                    visit(value)
                elif isinstance(value, (str,int)) and (k.lower()=="id" or k.lower().endswith("_id")):
                    found[k.lower()] = str(value)
                    found.setdefault("id",str(value))
    for line in text.splitlines():
        try:
            visit(json.loads(line))
        except ValueError:
            pass
    for match in re.finditer(r"\bid[ :=#]+([\w.-]+)",text,re.I):
        found.setdefault("id",match[1])
    return found


def local_endpoint(url):
    try:
        endpoint = urlsplit(url)
        if (endpoint.scheme in ("http", "https") and endpoint.hostname in ("localhost", "127.0.0.1", "::1")
                and endpoint.username is None and endpoint.password is None):
            port = endpoint.port or (443 if endpoint.scheme == "https" else 80)
            return endpoint, port
    except ValueError:
        pass
    return None


def read_local_page(url):
    """Read only the declared loopback service, including same-service redirects."""
    endpoint, port = local_endpoint(url)
    for _ in range(4):
        cls = HTTPSConnection if endpoint.scheme == "https" else HTTPConnection
        host = "127.0.0.1" if endpoint.hostname == "localhost" else endpoint.hostname
        conn = cls(host, port, timeout=.75)
        path = (endpoint.path or "/") + ("?" + endpoint.query if endpoint.query else "")
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            code = response.status
            response.read(128)
            location = response.getheader("Location")
        except (OSError, HTTPException, ValueError) as error:
            return False, f"GET {path}: {type(error).__name__}"
        finally:
            conn.close()
        if code in (301, 302, 303, 307, 308) and location:
            target = local_endpoint(urljoin(endpoint.geturl(), location))
            if target and target[1] == port and target[0].scheme == endpoint.scheme:
                endpoint = target[0]
                continue
        return 200 <= code < 300, f"GET {path}: HTTP {code}"
    return False, "The documented local URL exceeded its redirect limit."


def run_command(args, cwd, output, urls=(), timeout=2.5):
    """One fresh Python process per CLI step, with the recipe's shared working directory."""
    with output.open("w+b") as log, output.with_suffix(".err").open("w+b") as err:
        child = subprocess.Popen([sys.executable, "-E", "-s", "-B", "--", *args],
                                 cwd=cwd, stdin=subprocess.DEVNULL, stdout=log, stderr=err)
        def probe(code, message):
            return {"process_id":child.pid, "exit":None, "probe_exit":code, "output":message}
        try:
            try:
                status = child.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                # On a documented local server invocation, verify a listener actually started.
                port = next((v for i,v in enumerate(args) if i and args[i-1] in ("--port","-p")), "")
                port = next((v.partition("=")[2] for v in args if v.startswith("--port=")), port)
                applicable = [u for u in urls if not port or str(local_endpoint(u)[1]) == port]
                if applicable:
                    if len(applicable) > 8:
                        return probe(None, "The guide exceeds the eight HTTP routes per service replay limit.")
                    checks = [read_local_page(url) for url in applicable]
                    return probe(0 if all(ok for ok, _ in checks) else 1, " | ".join(msg for _, msg in checks))
                if port.isdigit() and 0 < int(port) < 65536:
                    try:
                        with socket.create_connection(("127.0.0.1",int(port)),timeout=.2):
                            return probe(0,"Documented service accepted a local connection.")
                    except OSError:
                        pass
                return probe(None,"The example did not exit or expose its declared local port.")
            record = {"process_id":child.pid, "exit":status}
            for stream, key in ((log,"stdout"),(err,"stderr")):
                size = stream.seek(0, 2)
                stream.seek(max(0, size-1600))
                if size > 1600:
                    record[key+"_truncated"] = True
                record[key] = stream.read().decode(errors="replace")
            record["output"] = record["stdout"] + record["stderr"]
            return record
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


def expectation(row):
    """An optional literal JSON assertion follows the command on its own comment line."""
    fields = {"exit","stdout","stderr","json"}
    if row["assertion"] is not None:
        expected = json.loads(row["assertion"])
        # A directly printed JSON object or array is also an exact stdout assertion.
        if isinstance(expected, list) or (isinstance(expected, dict) and expected and not fields.intersection(expected)):
            expected = {"json":expected}
    elif row.get("exit_note"):
        code, note = row["exit_note"]
        expected = {"exit":int(code)}
        if stream := STREAM_NOTE.fullmatch(note):
            expected[stream[1].lower()] = json.loads(stream[2])
        elif plain := re.fullmatch(r"[,\s]*(stdout|stderr)\s*[:=]\s*(.+)",note,re.I):
            expected[plain[1].lower()] = plain[2].strip()
        elif note.lstrip(", ").startswith(("{","[")):
            expected["json"] = json.loads(note.lstrip(", "))
    else:
        return {"domain_rejection":True} if row["expect_rejection"] else {"exit":0}
    if (not isinstance(expected, dict) or not expected or set(expected) - fields
            or type(expected.get("exit",0)) is not int or not 0 <= expected.get("exit",0) <= 255
            or any(not isinstance(expected.get(key,""),str) for key in ("stdout","stderr"))
            or ("stdout" in expected and "json" in expected)):
        raise ValueError("Invalid CLI assertion")
    if row.get("prose_output") and "json" in expected:
        expected["prose_output"] = True
    return {"exit":0, **expected}


def _matches_report(actual, report):
    """A named time slot in descriptive output must contain a real ISO timestamp."""
    if isinstance(report, dict):
        return (isinstance(actual, dict) and actual.keys() == report.keys()
                and all(_matches_report(actual[k], v) for k, v in report.items()))
    if isinstance(report, list):
        return (isinstance(actual, list) and len(actual) == len(report)
                and all(_matches_report(a, b) for a, b in zip(actual, report)))
    if isinstance(report, str) and re.fullmatch(r"<(?:(?:UTC|ISO[- ]?8601) )?(?:timestamp|datetime)>", report, re.I):
        if not isinstance(actual, str) or not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?", actual):
            return False
        instant = datetime.fromisoformat(actual.replace("Z", "+00:00"))
        return "utc" not in report.lower() or instant.utcoffset() == timedelta(0)
    return type(actual) is type(report) and actual == report


def failure(actual, expected):
    code = actual.get("probe_exit", actual["exit"])
    output = actual["output"]
    if code is None:
        return "incomplete"
    if code and PARSER_ERROR.search(output):
        return "argument_error"
    if "Traceback (most recent call last)" in output or code < 0:
        return "process_error"
    if expected.get("domain_rejection"):
        return None if code and DOMAIN_ERROR.search(output) else "assertion_failed"
    if code != expected["exit"]:
        return "assertion_failed"
    if "stderr" in expected:
        if actual.get("stderr_truncated") or "stderr" not in actual:
            return "incomplete"
        if actual["stderr"].rstrip("\r\n") != expected["stderr"]:
            return "assertion_failed"
    if "stdout" in expected or "json" in expected:
        if actual.get("stdout_truncated") or "stdout" not in actual:
            return "incomplete"
        if "stdout" in expected:
            matches = actual["stdout"].rstrip("\r\n") == expected["stdout"]
        else:
            try:
                value = json.loads(actual["stdout"])
                matches = (_matches_report(value, expected["json"]) if expected.get("prose_output")
                           else json.dumps(value, sort_keys=True) == json.dumps(expected["json"], sort_keys=True))
            except (ValueError, RecursionError):
                matches = False
        if not matches:
            return "assertion_failed"
    return None


def failure_excerpt(stdout,stderr):
    """Keep an assertion from either stream even after a series of expected refusals."""
    lines=(stdout+"\n"+stderr).splitlines()
    findings=[s.strip() for s in lines if re.search(
        r"(?i)^\s*(?:\[?fail(?:ed|ure)?\b|not ok\b|assert(?:ionerror)?\b|expected\b)|"
        r"\b(?:traceback|[a-z]+error:)",s)]
    if findings:
        return " | ".join(dict.fromkeys([findings[0][:145],findings[-1][-150:]]))[:300]
    if stdout and stderr:
        return stdout[-149:]+"\n"+stderr[-150:]
    return (stdout or stderr)[-300:]


def replay(package, text):
    rows = []
    blocks = examples(text)
    urls = list(dict.fromkeys(url for match in re.findall(r"https?://[^\s`<>\"']+", text, re.I)
                             if local_endpoint(url := match.rstrip(".,;!*)"))))
    if sum(map(len,blocks)) > 48:
        return {"passed":False,"reason":"The guide exceeds the 48-example replay limit.","examples":[]}
    with tempfile.TemporaryDirectory() as scratch:
        for i, block in enumerate(blocks):
            cwd = Path(scratch)/str(i)
            shutil.copytree(package,cwd)
            values = {}
            for row in block:
                args = row["args"]
                record = {"line":row["line"], "command":row["command"], "recipe":i+1, "exit":None,
                          "failure_kind":"not_run"}
                rows.append(record)
                try:
                    record["expected"] = expectation(row)
                except (ValueError, RecursionError):
                    record.update(status="failed", output="Invalid expectation. Use exact JSON, or exit with stdout, stderr or json; no placeholders.")
                    continue
                if row["synopsis"]:
                    record["status"] = "synopsis"
                    continue
                if not args or not (cwd/args[0]).resolve().is_relative_to(cwd) or not (cwd/args[0]).is_file():
                    record.update(status="failed",output="Documented Python entry is missing or invalid.")
                    continue
                def resolve(m):
                    return values.get(next(s for s in m.groups() if s).lower(), m[0])
                bound = [PLACEHOLDER.sub(resolve,a) for a in args]
                if any(PLACEHOLDER.search(a) for a in bound):
                    record.update(status="template",output="Needs a value from a prior command.")
                    continue
                if any(arg in ("&&",";","||","|",">",">>","<") for arg in bound):
                    record.update(status="failed",output="A compound shell example needs individual runnable steps.")
                    continue
                record["argv"] = bound
                actual = run_command(bound,cwd,Path(scratch)/"output.log",urls)
                error = failure(actual, record["expected"])
                if error == "assertion_failed" and actual["exit"] and record["expected"].get("exit") == 0:
                    earlier = next((p for p in reversed(rows[:-1]) if p["recipe"] == i+1
                                    and p.get("argv") == bound and p["status"] == "passed" and p["exit"] == 0),None)
                    if earlier:
                        record["previous_success_line"] = earlier["line"]
                if actual["exit"] == 0:
                    values.update(printed_values(actual["stdout"]))
                output = actual.pop("output")
                stderr = actual.pop("stderr", "")
                excerpt=None
                if error and len(output)>300 and actual.get("stdout") and stderr:
                    excerpt=failure_excerpt(actual["stdout"],stderr)
                if "stderr" in record["expected"]:
                    actual["stderr"] = stderr[-300:]
                if not stderr:
                    actual.pop("stdout", None)
                elif "stdout" in actual:
                    # Keep stdout separate whenever it differs from the combined diagnostic.
                    actual["stdout"] = actual["stdout"][-300:]
                if len(output) > 300:
                    actual["output_truncated"] = True
                record.update(**actual, status="failed" if error else "passed",
                              failure_kind=error, output=output[-300:], **({"failure_excerpt":excerpt} if excerpt else {}))
    failures = [r for r in rows if r["status"] == "failed"]
    # Unbound placeholders are examples, not execution evidence. A real invocation of the
    # same entry/operation may cover a compact synopsis in another section.
    def shape(row):
        args = row["args"]
        return (args[0] if args else "", tuple(a for a in args[1:] if a.startswith("--")),
                next((a for a in args[1:] if a.islower() and a.isalpha()),""))
    flat = [r for block in blocks for r in block]
    covered = {shape(r) for r,o in zip(flat, rows) if o["status"]=="passed"}
    for example, record in zip(flat,rows):
        if record["status"] == "template" and shape(example) not in covered:
            failures.append(record)
    if not failures and rows and not any(r["status"]=="passed" for r in rows):
        failures = [rows[0]]
    reason = " | ".join(f"Line {r['line']}: {r['command']} — {r['failure_kind']} "
                        f"(expected {r.get('expected')}, exit {r['exit']}): {r.get('failure_excerpt') or r.get('output') or 'no runnable example'}"
                        for r in failures[:2])
    repeated = next((r for r in failures if "previous_success_line" in r),None)
    if repeated:
        reason = (f"Line {repeated['line']} repeats a successful command from line "
                  f"{repeated['previous_success_line']} in the same working directory. "
                  "Use an independent store for an unrelated example or declare a deliberate refusal explicitly. "
                  + reason)
    return {"passed":not failures and bool(rows),"reason":reason,"examples":rows}


def encode_report(report):
    """Keep the entire validated command log, including large expected JSON."""
    import base64, zlib
    text=json.dumps(report,ensure_ascii=False,separators=(",",":"))
    raw=text.encode("utf8")
    if len(raw)<28000:
        return text
    if len(raw)>1024*1024:
        raise ValueError("Replay receipt exceeds one MiB.")
    return "REPLAY1 "+base64.b64encode(zlib.compress(raw,6)).decode("ascii")


def decode_report(text):
    import base64, zlib
    if not isinstance(text,str):
        raise ValueError("Expected a complete replay receipt.")
    if not text.startswith("REPLAY1 "):
        return json.loads(text)
    try:
        decoder=zlib.decompressobj()
        data=decoder.decompress(base64.b64decode(text[8:].strip(),validate=True),1024*1024+1)
        if not decoder.eof or decoder.unused_data or len(data)>1024*1024:
            raise ValueError("Incomplete, oversized or trailing command receipt.")
        return json.loads(data.decode("utf8"))
    except zlib.error as exc:
        raise ValueError("Invalid command receipt.") from exc


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    print(encode_report(replay(base/"delivery",(base/"guide.md").read_text(encoding="utf-8"))))
