"""A release needs an observed exclusive update when that is part of the request."""
import re

MANIFEST = 'shared-check.json'
DECLARATION_ERROR = 'INVALID_SHARED_DECLARATION'
_MANIFEST_NOTE = ('shared-check.json is the runner interface declaration. Give it entry and operation mappings. '
                  'Keep booking, inventory or other live records in a separate file/database at {store}. ')

_BUILD = re.compile(r'\b(build|develop|implement|extend|fix|ship|deliver|create|repair)\b|搭建|实现|开发|修复|创建', re.I)
_APP = re.compile(r'\b(system|service|application|app|backend|api|tool|registry|queue|scheduler|calendar|platform|cli|program|database|ledger)\b|系统|服务|程序|工具|应用', re.I)
_SHARED = re.compile(r'\b(shared|multi[- ]?(?:user|client)|(?:different|multiple|several|independent|two) (?:users|clients|people)|concurren\w*|simultaneous\w*|team)\b|共享|并发|多用户|多客户端|同时', re.I)
_CONFLICT = re.compile(r'\b(double[- ]?book\w*|overlap\w*|conflict\w*|exclusive\w*|competing|race condition|oversell\w*|overbook\w*|duplicate\w*|reserve\w*|reservation\w*|bookings?|claim\w*|one winner|only one|same (?:item|resource|slot|unit|seat))\b|重复预订|重复预约|冲突|互斥|超卖|抢占|同一资源', re.I)
_MUTATE = re.compile(r'\b(?:edit|updat(?:e|ing)|mutat(?:e|ing)|save|append|contribut(?:e|ing)|track|writ(?:e|ing)|modif(?:y|ying)|add)\w*\b|编辑|修改|写入|更新|保存|添加', re.I)
_READ_ONLY = re.compile(
    r'\b(?:read[- ]only|view[- ]only)\s+(?:(?:shared|public|web)\s+)*(?:applications?|apps?|dashboard|system|service|viewer|tool|site)\b'
    r'|\b(?:application|app|dashboard|system|service|viewer|it)\s+(?:(?:is|must|should|will|be|remain|stay|strictly)\s+)*'
    r'(?:read[- ]only|view[- ]only)\b|\bstatic (?:dashboard|visualization)\b'
    r'|(?:只读|只展示)(?:的)?(?:看板|系统|应用|界面)|(?:系统|应用|界面)(?:应为|为|是|仅供)?只读', re.I)
_ONLY_ONE_USER = re.compile(r'\b(?:single[- ](?:user|client) only|only (?:one|a single) (?:user|client)|no (?:multi[- ]user|shared state) (?:support|needed))\b|仅(?:需|限)单用户|只(?:需|要)单用户', re.I)
_INTERVAL = re.compile(r'\b(?:intervals?|time[- ]?(?:slots?|windows?|ranges?)|scheduling|appointments?|from \d{1,2}:\d\d|availability|meeting rooms?|facility booking|equipment reservation)\b|时段|区间|时间段|可用时段|场地预约', re.I)
_CALENDAR = re.compile(r'\b(?:calendar|dates?|days?|appointments?|meeting rooms?|venues?|facility booking|equipment reservation)\b|日历|日期|会议室|场地|预约日期', re.I)
_RELEASE = re.compile(r'\b(?:cancel\w*|releas(?:e|ing)|rebook\w*|free up)\b|取消|释放|重新预订', re.I)
_DOCUMENT = re.compile(r'\b(?:write|build|create|deliver|draft|prepare|produce)\s+(?:me\s+|us\s+)?(?:an?\s+|the\s+)?(?:technical\s+)?(?:report|essay|slides?|presentation|document|guide|explanation|design proposal)\b|^(?:explain|describe|summarize)\b|撰写报告|制作幻灯片|^解释', re.I)


_CONCURRENT = re.compile(r"\b(?:multi[- ]?(?:user|client)|concurren\w*|simultaneous\w*|"
                         r"independent (?:clients|users)|shared (?:state|storage|database|store))\b|"
                         r"并发|多用户|多客户端|同时", re.I)


def _shared_scope(text):
    """Historical collaboration does not commission a new two-writer protocol."""
    build = _BUILD.search(text)
    if not build:
        return ""
    # Keep explicit concurrency requirements even when the requester states them first.
    scope = text if _CONCURRENT.search(text[:build.start()]) else text[build.start():]
    return scope


def shared_mode(goal):
    text = ' '.join(goal.split())
    if not (_BUILD.search(text) and _APP.search(text)) or _DOCUMENT.search(text) or _READ_ONLY.search(text):
        return None
    scope = _shared_scope(text)
    if not _SHARED.search(scope):
        return None
    if _CONFLICT.search(scope):
        if _INTERVAL.search(text):
            name = 'calendar_interval' if _CALENDAR.search(text) else 'interval'
            return name + '_release' if _RELEASE.search(text) else name
        return 'exclusive'
    if _MUTATE.search(scope):
        return 'independent_updates'
    return None


def needs_shared_check(goal):
    return shared_mode(goal) is not None


def instructions(mode):
    action = 'update' if mode == 'independent_updates' else 'claim'
    if mode in ('interval','interval_release','calendar_interval','calendar_interval_release'):
        dated = mode.startswith('calendar_')
        date_argument = '"{date}",' if dated else ''
        calendar = (' The runner supplies a valid ISO civil {date}; validate or normalize calendar input in the '
                    'actual booking/read/cancel routes before using it as a storage key. An alternate spelling '
                    'of the same day cannot create a second booking; impossible dates must be rejected. '
                    'Use {date} in each operation in the manifest.' if dated else '')
        release = (f' Also supply "release":["cancel","{{key}}",{date_argument}"{{start}}","{{end}}","--db","{{store}}"] '
                   'mapped to your normal public cancellation operation. When users need records of changes, '
                   'have this operation free the resource and persist the change in the ordinary store, '
                   'for example as a cancelled status or a dated event. Keep active lookups and historical '
                   'counts distinct. Document which public operation creates each recorded change.'
                   if mode.endswith('_release') else '')
        return (_MANIFEST_NOTE + 'Export the actual user-facing interval application plus shared-check.json. Test and submit those '
                'exact files together using code.test. This acceptance exercises the normal book/reserve command, '
                'not a parallel claim-only command. Example for a CLI: {"entry":"app.py",'
                '"claim":["book","{key}",' + date_argument + '"{start}","{end}","{owner}","--db","{store}"],'
                '"lookup":["show","{key}",' + date_argument + '"{start}","{end}","--db","{store}"]}. '
                'Map your ACTUAL commands/arguments; a composite lookup key is allowed. Add "keys":["resource A",'
                '"resource B"] if names are preconfigured. The runner supplies resource, owner, shared store and '
                'half-open HH:MM ranges, and checks two simultaneous overlapping but unequal intervals have exactly '
                'one winner. The losing user must receive a clear conflict message and both users must remain able '
                'to complete their next valid action, including simultaneous first use of an empty store. '
                'A fresh lookup of the winning booking must print that owner. An adjacent interval and '
                'the same interval on a different resource must both work. A collision exits nonzero; a success exits 0.'
                + release + calendar + ' Include the ACTUAL release property in the same JSON object when cancellation is requested. '
                'An alternate test backend or a browser-local frontend is insufficient. An HTTP service can declare '
                'server_args, claim/lookup/release methods and paths, and JSON fields with the same placeholders.')
    invariant = ('Two simultaneous writes to different keys must both survive. A fresh lookup from an independent '
                 'client must return the corresponding value for each key.' if action == 'update' else
                 'For two simultaneous claims on one resource, exactly one client succeeds. The other returns '
                 'a nonzero CLI status with a clear conflict explanation, HTTP 409/423, or HTTP 400/422 '
                 'explaining the conflict. The loser can then '
                 'claim a free resource and the winner can read it. A fresh third client observes the winner.')
    return (_MANIFEST_NOTE + invariant + ' Export the real application and shared-check.json together, then run code.test and '
            'return those exact tested versions. Describe the actual public Python CLI commands in the manifest, '
            'for example: {"entry":"app.py","ACTION":["ACTION","{key}","{owner}","--db","{store}"],'
            '"lookup":["show","{key}","--db","{store}"]}. Use the actual command order, fixed inputs and '
            'optional "keys":["valid first resource","valid second resource"] when keys are predefined. '
            'For a release operation that takes the identifier returned by a successful creation, use {record_id}. '
            'The runner supplies unpredictable owner/value tokens; lookup must report only the current value '
            'for the requested key without receiving an owner token. Successful commands exit 0. For a public '
            'HTTP API include server_args with {port} and {store}; ACTION={"method":"POST","path":"/items/{key}",'
            '"json":{"owner":"{owner}"}}, lookup={"method":"GET","path":"/items/{key}"}. A browser UI '
            'also needs verification of its own mutation and lookup paths. Do not substitute an unrelated test '
            'backend. Report any unverified interface explicitly.').replace('ACTION',action)


def declaration_repair(files, mode):
    """Show source hints from pinned bytes; never import or run the candidate on the host."""
    sources = {}
    for name, data in files.items():
        if name.endswith('.py') and len(sources) < 4:
            matches = re.findall(rb"""\.add_parser\(\s*['"]([a-zA-Z][\w.-]{0,48})['"]""", data[:131072])
            sources[name] = list(dict.fromkeys(x.decode('ascii') for x in matches))[:16]
    return {"manifest": MANIFEST, "mode": mode, "source_cli_name_hints": sources,
            "action": "Read the exported application's command definitions. Edit shared-check.json in your workspace; "
                      "if the original application needs its data template, keep it at a separate path. Export the "
                      "corrected declaration, retain the matching application reference, and submit both versions "
                      "to code.test. If the expected public interface is unavailable, tell the leader which operation is missing.",
            "interface_example": instructions(mode)}


def repeated_declaration(task, arguments, mode, runner_id):
    """A static rejection applies only to an identical caller/task, suite, mode and candidate."""
    from evo_ma.contracts import canonical_json

    refs = arguments.get("artifact_refs", [])
    if (not isinstance(refs, list) or arguments.get("suite", "public") != "public"
            or set(arguments) - {"artifact_ref", "artifact_refs", "suite", "timeout_s"}):
        return None
    if "artifact_ref" in arguments:
        refs = [arguments["artifact_ref"], *refs]
    if not refs or not all(isinstance(ref, dict) for ref in refs):
        return None
    candidate = sorted(canonical_json(ref) for ref in refs)
    for obs in reversed(task["observations"]):
        if obs["type"] != "tool" or obs["status"] != "success" or not obs.get("evidence_event_ids"):
            continue
        receipt = obs["payload"]
        data = receipt.get("data", {})
        prior = data.get("shared_contention") or {}
        if (receipt.get("ok") and not receipt.get('truncated') and receipt.get("request_id") == obs["request_id"]
                and data.get("tool_name") == "code.test" and runner_id and data.get("sandbox_verification_id") == runner_id
                and sorted(canonical_json(ref) for ref in data.get("artifact_refs", [])) == candidate):
            if (prior.get("mode") == mode and prior.get("status") == "inconclusive"
                    and prior.get("error_code") == DECLARATION_ERROR and data.get("declaration_repair")):
                return obs["request_id"], prior["reason"], data["declaration_repair"]
            return None
    return None


def required_for_run(state):
    root = state['tasks'][state['root_task_id']]['input']
    goal = ' '.join([root['goal'], *root.get('acceptance', [])])
    updates = [m['content'] for m in state.get('messages', []) if m['sender'] == 'human'
               and m['scope_id'] == root['scope_id'] and not m['message_id'].startswith('history-')]
    return required_for_request(goal, updates)


def required_for_request(goal, updates=()):
    if updates and (limit := _ONLY_ONE_USER.search(updates[-1])):
        prefix = updates[-1][max(0,limit.start()-55):limit.start()]
        if not re.search(r"\b(?:not|never|avoid|don't|do not)\b[^.!?;]{0,45}$|(?:不要|不能|并非|不是)[^。！？；]{0,20}$",prefix,re.I):
            return None
    return shared_mode(goal + ' ' + ' '.join(updates))


def confirmed_failure(data, digests, mode):
    """Bind the observed failure to the executable, declaration and runtime dependencies."""
    proof = data.get("shared_contention") or {}
    files = proof.get("file_hashes") or {}
    if (data.get("tool_name") != "code.test" or not data.get("sandbox_verification_id")
            or data.get("passed") is not False or proof.get("status") != "failed"
            or proof.get("mode", "exclusive") != mode or proof.get("clients") != 2
            or not isinstance(proof.get("reason"), str) or not files.get(MANIFEST)):
        return None
    runtime = {name:sha for name,sha in files.items() if not name.lower().endswith((".md", ".txt", ".rst"))}
    if not set(runtime.values()) <= digests or not any(name.endswith(".py") for name in runtime):
        return None
    entry = proof.get("entry")
    if entry not in runtime:
        entry = next(name for name in runtime if name.endswith(".py"))
    exercise = ("start two independent clients on a fresh shared store; submit overlapping unequal intervals"
                if "interval" in mode else "start two independent clients on a fresh shared store; claim the same resource")
    criterion = "one winner, clear conflict for the other user, both clients can continue and a fresh lookup sees the winner"
    if mode == "independent_updates":
        exercise = "start two independent clients on a fresh shared store and concurrently write distinct records"
        criterion = "both updates succeed and their values are independently retrievable"
    return {"filename":entry,"mode":mode,"observed":proof["reason"],"reproduce":exercise,
            "repair":f"Fix {entry} or the implicated shared-state implementation, export the corrected bytes and rerun "
                     f"the same {mode} check. Pass condition: {criterion}."}


def failure_message(finding):
    return f"{finding['filename']}: {finding['observed']} Reproduce: {finding['reproduce']}. {finding['repair']}"


def shared_delivery_gap(engine, task, proposed):
    from evo_ma.contracts import canonical_json

    state = engine.state
    mode = required_for_run(state)
    if task['input']['task_id'] != state['root_task_id'] or not mode:
        return None
    scope = task['input']['scope_id']
    refs = proposed['artifact_refs']
    published = {canonical_json(r) for r in refs}
    required = {canonical_json(r) for r in refs if r.get('media_type') not in ('text/markdown','text/plain')}
    digests = {r.get('sha256') for r in refs}
    passed = False
    for request in state['requests'].values():
        result = request.get('result') or {}
        data = result.get('data') or {}
        if (request['scope_id'] != scope or not result.get('ok') or result.get('truncated')
                or result.get('request_id') != request['request_id'] or data.get('tool_name') != 'code.test'
                or not data.get('sandbox_verification_id')):
            continue
        if finding := confirmed_failure(data,digests,mode):
            return failure_message(finding)
        proof = data.get('shared_contention') or {}
        tested = {canonical_json(r) for r in data.get('artifact_refs', [])}
        if (data.get('passed') is True and proof.get('status') == 'passed' and proof.get('mode', 'exclusive') == mode
                and proof.get('clients') == 2 and proof.get('rounds') == 3
                and proof.get('file_hashes', {}).get(MANIFEST) and required and required <= tested <= published):
            passed = True
    if passed:
        return None
    from .repair_evidence import retained_check
    passed, changed = retained_check(engine, scope, refs, mode)
    if passed:
        return None
    if changed:
        return (f"The prior two-client check does not cover the current delivery. Changed inputs: {changed}. "
                f"Run code.test on the exact current runtime package. " + instructions(mode))
    return ('The exact delivered application lacks a verified two-client contention check. Ask the producer to '
            'export its real shared application and shared-check.json together, run code.test on those versions, '
            'correct any failed invariant and return the tested files. ' + instructions(mode))
