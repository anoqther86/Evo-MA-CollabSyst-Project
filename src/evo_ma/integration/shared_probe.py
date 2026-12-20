"""Trusted program executed as a separate process inside the verified, disconnected runner."""
import http.client
from hashlib import sha256
import json
import os
import re
from datetime import date, timedelta
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

if __package__:
    from .cli_usage import commands, option_scope, parser_rejected
elif "__file__" in globals():
    from cli_usage import commands, option_scope, parser_rejected


class Inconclusive(ValueError):
    pass


class InvalidDeclaration(Inconclusive):
    """A static error in this exact snapshot, before any client is started."""


class RejectedCLI(Inconclusive):
    def __init__(self, invocation, diagnostic):
        super().__init__(diagnostic)
        self.invocation = invocation


def declaration(condition, message):
    if not condition:
        raise InvalidDeclaration("shared-check.json: " + message)


def require(condition, message):
    if not condition:
        raise Inconclusive(message)


def subst(text, values):
    require(isinstance(text, str) and len(text) <= 1024, 'Expected bounded native argument strings.')
    for name, value in values.items():
        text = text.replace('{' + name + '}', str(value))
    return text


def cli_args(items, values):
    require(isinstance(items, list) and len(items) <= 32, 'Expected a native argument list.')
    return [subst(s, values) for s in items]


def http_call(port, method, path, data):
    client = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    try:
        client.request(method, path, json.dumps(data).encode() if data is not None else None,
                       {'Content-Type':'application/json'})
        response = client.getresponse()
        return response.status, response.read(16385)
    finally:
        client.close()


# Both adapter processes register readiness BEFORE the controller releases the pipe.
# Each then independently execs the actual CLI or sends its own HTTP request.
CLIENT = '''import os,sys,json,http.client
kind,ready,start,*args=sys.argv[1:]
os.write(int(ready),b'r');os.close(int(ready));os.read(int(start),1);os.close(int(start))
if kind == 'cli': os.execv(sys.executable,[sys.executable,'-B',*args])
port,method,path,body=args
c=http.client.HTTPConnection('127.0.0.1',int(port),timeout=3)
c.request(method,path,body.encode() if body else None,{'Content-Type':'application/json'})
r=c.getresponse();status=r.status;content=r.read(16385);c.close()
sys.stdout.buffer.write(content)
sys.exit(0 if 200<=status<300 else 1 if status in (409,423) else 3 if status in (400,422) else 2)
'''


def _clients(kind, operations, homes):
    import select

    ready_r, ready_w = os.pipe()
    start_r, start_w = os.pipe()
    processes = []
    outputs = []
    deadline = time.monotonic()+5
    try:
        for args, home in zip(operations, homes):
            env = {'PATH':os.defpath, 'HOME':str(home), 'TMPDIR':str(home), 'PYTHONDONTWRITEBYTECODE':'1'}
            output = tempfile.TemporaryFile(dir=home)
            outputs.append(output)
            processes.append(subprocess.Popen([sys.executable,'-I','-c',CLIENT,kind,str(ready_w),str(start_r),*args],
                cwd=home,env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,
                pass_fds=(start_r,ready_w)))
        ready = 0
        while ready < len(processes):
            require(select.select([ready_r],[],[],max(0, deadline-time.monotonic()))[0], 'Client readiness timed out.')
            ready += len(os.read(ready_r, len(processes)-ready))
        os.write(start_w,b'g'*ready)
        values=[]
        for proc, output in zip(processes,outputs):
            rc=proc.wait(timeout=max(.01,deadline-time.monotonic()))
            output.seek(0)
            data = output.read(16385)
            require(len(data)<=16384,'Client response exceeded the observable output limit.')
            values.append((rc,data.decode('utf-8','replace')))
        return values
    finally:
        for proc in processes:
            if proc.poll() is None: proc.kill()
            proc.wait()
        for handle in outputs: handle.close()
        for fd in (ready_r,ready_w,start_r,start_w): os.close(fd)


def _store_state(directory):
    # A usage error after a write is not evidence that the operation was never run.
    paths = [directory/name for name in ('shared.db','shared.db-wal','shared.db-journal')]
    result=[]
    for path in paths:
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_size>8*1024*1024)):
            raise Inconclusive('The shared store exceeds the supported ordinary-file limits.')
        if path.exists():
            result.append((path.name,sha256(path.read_bytes()).digest()))
    return result


def clients(kind, operations, homes):
    before = _store_state(homes[0].parent) if kind == 'cli' else None
    results = _clients(kind,operations,homes)
    if kind == 'cli':
        for argv,(rc,text) in zip(operations,results):
            if parser_rejected(rc,text):
                if before != _store_state(homes[0].parent) or any(code == 0 for code,_ in results):
                    raise Inconclusive("The CLI printed a usage error alongside a successful operation or a changed store. "
                                       "Inspect the declaration and the actual records before rerunning.")
                raise RejectedCLI(argv,text[:450])
    return results


def conflict_problem(kind, response):
    code, message = response
    if 'Traceback (most recent call last)' in message or code < 0:
        cause = ' (database locked)' if 'database is locked' in message.lower() else ''
        reason = 'The losing client crashed' + cause + ' instead of reporting an ordinary conflict.'
        # Keep bounded, useful traceback metadata. Client output may contain
        # private records or full paths; never copy arbitrary exception messages.
        stack = message.rsplit('Traceback (most recent call last):', 1)[-1]
        errors = re.findall(r'^([A-Za-z][\w.]{0,70}(?:Error|Exception)):', stack, re.M)
        frames = re.findall(r'^\s*File "(?:[^"\r\n]*/)?([\w.-]{1,100}\.py)", line (\d{1,7})\b', stack, re.M)
        if errors and frames:
            filename, line = frames[-1]
            reason += f' Client traceback: {errors[-1]} at {filename}:{line}.'
        return reason
    clear = re.search(r'\b(?:conflict\w*|overlap\w*|unavailable|occupied|taken|in use|full|sold out|'
                      r'already\b.{0,55}\b(?:held|exists?|claimed|booked|assigned|taken|reserved|allocated|leased|in use)|'
                      r'no (?:longer (?:available|free)|availability)|not (?:available|free))\b',message,re.I)
    if kind == 'http':
        if code == 1 or (code == 3 and clear):
            return None
        return 'The losing HTTP client did not receive a conflict status or a client error explaining the conflict.'
    if code <= 0 or not clear:
        return 'The losing CLI client did not explain that the requested resource was unavailable.'
    return None


def created_id(text):
    """Use only a single public identifier returned by the successful creation."""
    try:
        data=json.loads(text)
    except ValueError:
        data=None
    if isinstance(data,dict):
        ids={str(v) for k,v in data.items() if (k=="id" or k.endswith("_id"))
             and type(v) in (str,int) and re.fullmatch(r"[\w.-]{1,80}",str(v))}
        return ids.pop() if len(ids)==1 else None
    match=re.search(r"(?im)^\s*(?:created|booked|reserved|claimed|registered|issued)\s+"
                    r"(?:id\s*[:=#]?\s*)?([0-9]+)\b",text)
    return match[1] if match else None


def lookup_contains(kind, response, owner, key, start, end, day):
    """Interpret a CLI occupied status only for the requested reservation."""
    code, body = response
    if code == 0:
        return owner in body
    if kind != 'cli':
        return False  # Retain the existing HTTP client's business-status contract.
    if code != 1:
        raise Inconclusive('The lookup did not return a usable reservation status.')
    lines = [s.strip() for s in body.splitlines() if s.strip()]
    if len(lines) != 1 or re.search(r'\b(?:error|exception|traceback|usage|failed|locked|invalid)\b', body, re.I):
        raise Inconclusive('The lookup reported an execution or argument error.')
    line = lines[0]
    if re.match(r'^(?:free|available|vacant|not found|no (?:bookings?|reservations?|records?))\b', line, re.I):
        return False
    def contains(value):
        return re.search(r'(?<![\w.-])' + re.escape(value) + r'(?![\w.-])', line) is not None
    if (not re.match(r'^(?:booked|reserved|occupied|taken|in use)\b', line, re.I)
            or not contains(key)
            or re.findall(r'(?<!\d)\d\d:\d\d(?!\d)', line) != [start, end]
            or (day and re.findall(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)', line) != [day])):
        raise Inconclusive('Nonzero lookup did not identify the requested occupied resource and interval.')
    return contains(owner)


def interval_check(kind, operation, keys, owners, homes, with_release, calendar_date, trial):
    # The other contender requests a genuinely overlapping, unequal window. The
    # boundary and adjacent record are determined by the *observed* winner.
    a, b = keys
    # Include partial overlap, strict containment and equal-start intervals.
    patterns = [((0,60),(30,90)), ((0,90),(30,60)), ((0,90),(0,60))]
    base = 60 * (8 + secrets.randbelow(6))
    def clock(minutes):
        return f'{minutes//60:02d}:{minutes%60:02d}'
    bounds = patterns[trial]
    windows = [(clock(base+lo),clock(base+hi)) for lo,hi in bounds]
    race = [operation('claim',a,owners[i],*window) for i,window in enumerate(windows)]
    race_results = clients(kind,race,homes[:2])
    codes = [rc for rc,_ in race_results]
    if codes.count(0) != 1:
        return None, ('Both users reserved overlapping intervals on one resource.' if codes==[0,0] else
                      'Neither user could reserve a fresh eligible interval.')
    winner=codes.index(0)
    loser=1-winner
    if problem := conflict_problem(kind,race_results[loser]):
        return None,problem
    start,end=windows[winner]
    def call(op,key,owner,lo,hi,client,day=None):
        if op!="release":
            return clients(kind,[operation(op,key,owner,lo,hi,day)],[homes[client]])[0]
        record_id=created_id(race_results[winner][1])
        try:
            return clients(kind,[operation(op,key,owner,lo,hi,day,record_id=record_id)],[homes[client]])[0]
        except RejectedCLI as error:
            error.release_id=record_id
            raise
    def has(key,owner,lo,hi,client=2,day=None):
        response = call('lookup',key,'',lo,hi,client,day)
        return lookup_contains(kind,response,owner,key,lo,hi,day or (calendar_date.isoformat() if calendar_date else None))
    if not has(a,owners[winner],start,end):
        return None,'An independent lookup did not show the winning reservation.'
    neighbor=secrets.token_hex(12)
    adjacent=(end,clock(base+bounds[winner][1]+60))
    if call('claim',a,neighbor,*adjacent,loser)[0] or not has(a,neighbor,*adjacent):
        return None,'After losing the conflict, that client could not reserve and retain an adjacent free interval.'
    if call('claim',b,owners[2],start,end,winner)[0] or not has(b,owners[2],start,end):
        return None,'After winning the conflict, that client could not reserve an unrelated free resource.'
    if calendar_date:
        token=secrets.token_hex(12)
        d=calendar_date
        alternative=f'{d.year}-{d.month}-{d.day}'
        assert alternative!=d.isoformat()
        alternate_rc, alternate_message = call('claim',a,token,start,end,1,alternative)
        if alternate_rc==0:
            return None,'An alternative spelling of the same civil date created a duplicate reservation.'
        require('Traceback (most recent call last)' not in alternate_message,'Alternate date validation crashed.')
        if not has(a,owners[winner],start,end):
            return None,'After the alternate date request, the original owner was no longer visible.'
        invalid_rc, invalid_message = call('claim',a,token,start,end,1,f'{d.year}-02-30')
        if invalid_rc==0:
            return None,'The public application accepted an impossible civil date.'
        require('Traceback (most recent call last)' not in invalid_message,'Invalid civil date crashed the client.')
        other_day=(d+timedelta(days=1)).isoformat()
        if call('claim',a,token,start,end,1,other_day)[0] or not has(a,token,start,end,0,other_day):
            return None,'A different valid day could not accept and preserve its own booking.'
    if with_release:
        if call('release',a,owners[winner],start,end,0)[0] or has(a,owners[winner],start,end):
            return None,'Cancellation did not remove the selected booking from the shared state.'
        if call('claim',a,owners[1-winner],start,end,1)[0] or not has(a,owners[1-winner],start,end):
            return None,'Another user could not reserve the released interval.'
        if not has(a,neighbor,*adjacent) or not has(b,owners[2],start,end):
            return None,'Cancellation or rebooking changed an unrelated reservation.'
        if calendar_date and not has(a,token,start,end,1,other_day):
            return None,'Cancellation on one day changed another day’s booking.'
    return {'winner':winner+1,'overlap_rejected':True,'clear_conflict':True,'both_clients_continued':True,'adjacent_preserved':True,
            'other_resource_preserved':True,'release_and_rebook':with_release,
            'civil_date_boundaries':bool(calendar_date)},None


def probe(root, expected_mode='declared'):
    # Corrections are scoped to this immutable entry and run. Restart on a fresh
    # store so every round still exercises two independent, synchronized clients.
    rules = {}
    repairs = []
    while True:
        try:
            result = _probe(root,expected_mode,rules)
            if repairs:
                result['command_repairs'] = repairs
            return result
        except RejectedCLI as error:
            entry, *argv = error.invocation
            with tempfile.TemporaryDirectory() as folder:
                def help_for(arguments):
                    rc,text = _clients('cli',[[entry,*arguments]],[Path(folder)])[0]
                    return text if rc == 0 else ''
                general = help_for(['--help'])
                matches = [v for v in argv if v in commands(general)]
                command = matches[0] if len(matches) == 1 else None
                sub = help_for([command,'--help']) if command else ''
            corrected = option_scope(argv,command,general,sub) if command and sub else None
            id_only = bool(command and getattr(error,'release_id',None) and
                           re.search(r"(?im)^usage:\s+[^\n]*?\s"+re.escape(command)
                                     +r"(?:\s+\[-h\])?\s+(?:\w+_)?id\s*$",sub))
            if (corrected is None and not id_only) or command in rules or len(rules) == 3:
                return {'status':'inconclusive','error_code':'INVALID_SHARED_DECLARATION','mode':expected_mode,
                        'reason':f'The CLI rejected the declared arguments. Check {Path(entry).name} --help '
                                 f'and its operation help, correct shared-check.json, and retest. {error}',
                        'command_repairs':repairs}
            rules[command]=(general,sub,id_only)
            repairs.append({'entry':Path(entry).name,'command':command,'basis':'entry and subcommand --help',
                            'change':('Used the winning operation’s returned ID for the documented release argument.'
                                      if id_only else 'Placed the existing option and its value at their documented scope.')})


def _probe(root, expected_mode, rules):
    root=root.resolve()
    path=root/'shared-check.json'
    declaration(path.is_file(),'Export shared-check.json describing the actual user-facing CLI or HTTP operations.')
    try:
        spec=json.loads(path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidDeclaration('shared-check.json must be UTF-8 JSON: ' + str(exc)[:130]) from exc
    declaration(isinstance(spec,dict),'Expected an object mapping public commands to arguments.')
    allowed={'entry','keys','claim','update','lookup','release','server_args'}
    expected_action = 'update' if expected_mode == 'independent_updates' else 'claim'
    required={'entry','lookup'}
    if expected_mode != 'declared' or not ('claim' in spec or 'update' in spec):
        required.add(expected_action if expected_mode != 'declared' else 'claim or update')
    if expected_mode.endswith('_release'):
        required.add('release')
    unknown, missing = set(spec)-allowed, required-set(spec)
    if unknown or missing:
        # Property names are untrusted data. Keep values, file contents and secrets out of diagnostics.
        fields = []
        if missing:
            fields.append('missing fields ' + ', '.join(sorted(missing)))
        if unknown:
            fields.append('unsupported fields ' + ', '.join(json.dumps(k[:48]) for k in sorted(unknown)[:6]))
        raise InvalidDeclaration(f'shared-check.json for current user requirement {expected_mode}: ' + '; '.join(fields) +
            '. This file declares the test interface. Store application records separately at {store}.')
    declaration(('claim' in spec) != ('update' in spec),'Specify exactly one public mutation: claim or update.')
    action='claim' if 'claim' in spec else 'update'
    mode='exclusive' if action=='claim' else 'independent_updates'
    ranges=action=='claim' and any(x in json.dumps(spec['claim']) for x in ('{start}','{end}'))
    if ranges:
        mode = 'calendar_interval' if '{date}' in json.dumps(spec['claim']) else 'interval'
        if 'release' in spec and expected_mode not in ('interval','calendar_interval'):
            mode += '_release'
    declaration(expected_mode in ('declared',mode),
        f'The declared operation selects {mode}; the current user requirement is {expected_mode}. Map the matching mutation, interval/date arguments and release when required.')
    declaration(isinstance(spec['entry'],str) and bool(spec['entry']) and len(spec['entry']) < 256,
                'entry must name the exported user-facing Python file.')
    entry=(root/spec['entry']).resolve()
    declaration(entry.is_relative_to(root) and entry.is_file() and entry.suffix=='.py' and not any(
        x.startswith(('test_','test.','probe_')) or x in ('tests','fixtures') for x in entry.relative_to(root).parts),
        'The entry must be the actual delivered user application.')
    kind='http' if 'server_args' in spec else 'cli'
    html=list(root.rglob('*.html'))+list(root.rglob('*.htm'))
    require(not html,'The browser UI needs a two-client browser test. A separate CLI or HTTP service cannot verify frontend behavior.')
    keys=spec.get('keys')
    declaration(keys is None or isinstance(keys,list) and len(keys)>=2 and all(
        isinstance(k,str) and 0<len(k)<=128 for k in keys) and len(set(keys))>=2,
        'Specify at least two distinct usable resource keys.')
    if keys:
        keys=list(dict.fromkeys(keys))[:2]
    def arguments(values, field):
        declaration(isinstance(values,list) and len(values)<=32 and all(
            isinstance(value,str) and len(value)<=1024 for value in values),
            f'{field} must be an array of at most 32 CLI argument strings in actual command order.')
    if kind=='http':
        arguments(spec['server_args'], 'server_args')
    for op in ('lookup',action,*(['release'] if 'release' in spec else [])):
        obj=spec[op]
        desc=json.dumps(obj)
        release_by_id=op=='release' and '{record_id}' in desc
        declaration('{key}' in desc or release_by_id, f'{op} must identify the supplied resource using {{key}} or its returned release ID.')
        if op != 'release':
            declaration(('{owner}' in desc)==(op==action), f'{op} must ' +
                        ('include {owner} for the requested value.' if op==action else 'look up {key} without passing {owner}.'))
        if ranges and not release_by_id:
            declaration('{start}' in desc and '{end}' in desc,f'{op} must map both {{start}} and {{end}} to its public arguments.')
        if mode.startswith('calendar_') and not release_by_id:
            declaration('{date}' in desc,f'{op} must include the supplied civil {{date}}.')
        if kind=='http':
            declaration(isinstance(obj,dict) and set(obj)<= {'path','method','json'} and
                    obj.get('method') in (('GET',) if op=='lookup' else ('POST','PUT','PATCH','DELETE')) and
                    isinstance(obj.get('path'),str) and obj['path'].startswith('/') and not obj['path'].startswith('//'),
                    f'{op} must declare a local HTTP path and its public read/mutation method.')
            if 'json' in obj:
                declaration(isinstance(obj['json'],dict) and all(isinstance(v,str) and len(v)<=1024 for v in obj['json'].values()),
                            f'{op}.json must map field names to string values or placeholders.')
        else:
            arguments(obj, op)
    findings=[]
    for trial in range(3):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp)
            homes=[work/x for x in ('client-a','client-b','client-c','server')]
            for home in homes: home.mkdir()
            values={'store':str(work/'shared.db')}
            calendar_date=None
            if mode.startswith('calendar_'):
                calendar_date=date.today()+timedelta(days=4+trial)
                while calendar_date.day>9 or calendar_date.weekday()>3:
                    calendar_date+=timedelta(days=1)
                values['date']=calendar_date.isoformat()
            server=None
            try:
                if kind=='http':
                    with socket.socket() as sock:
                        sock.bind(('127.0.0.1',0)); values['port']=sock.getsockname()[1]
                    server=subprocess.Popen([sys.executable,'-B',str(entry),*cli_args(spec['server_args'],values)],
                        cwd=homes[3],env={'PATH':os.defpath,'HOME':str(homes[3])},stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                    deadline=time.monotonic()+3
                    while time.monotonic()<deadline:
                        try:
                            status,landing=http_call(values['port'],'GET','/',None)
                            break
                        except OSError: time.sleep(.025)
                    else: raise Inconclusive('The public HTTP entry did not start.')
                    if status == 200 and any(tag in landing.lower() for tag in (b'<form',b'<script',b'<button')):
                        raise Inconclusive('The served browser interface needs a browser test of its own mutations.')
                def args(action,key,owner='',start='',end='',day=None,record_id=None):
                    v={**values,'key':key,'owner':owner,'start':start,'end':end}
                    if action=='release' and '{record_id}' in json.dumps(spec[action]):
                        require(record_id is not None,'The creation response did not identify a single record ID for release.')
                        v['record_id']=record_id
                    if day is not None: v['date']=day
                    if kind=='cli':
                        argv=cli_args(spec[action],v)
                        for command,(general,sub,id_only) in rules.items():
                            if command in argv:
                                argv=option_scope(argv,command,general,sub) or argv
                                if id_only and action=='release':
                                    require(record_id is not None,'The new winning creation did not return a record ID.')
                                    argv=[*argv[:argv.index(command)+1],record_id]
                        return [str(entry),*argv]
                    spec_row=spec[action]
                    p=subst(spec_row['path'],{k:quote(str(val),safe='') for k,val in v.items()})
                    body=spec_row.get('json')
                    if body is not None:
                        require(isinstance(body,dict) and all(isinstance(k,str) for k in body),'Expected JSON object fields.')
                        body={k:subst(val,v) for k,val in body.items()}
                    return [str(values['port']),spec_row['method'],p,json.dumps(body) if body is not None else '']
                k1,k2=keys or [secrets.token_hex(6) for _ in range(2)]
                owners=[secrets.token_hex(12) for _ in range(3)]
                def failed(reason):
                    return {'status':'failed','reason':reason,'mode':mode,'entry':spec['entry'],
                            'rounds':trial,'clients':2}
                if ranges:
                    finding, failure=interval_check(kind,args,(k1,k2),owners,homes,mode.endswith('_release'),calendar_date,trial)
                    if failure:
                        return failed(failure)
                    findings.append(finding)
                    continue
                race_keys = [k1,k1] if mode=='exclusive' else [k1,k2]
                racers=clients(kind,[args(action,k,x) for k,x in zip(race_keys,owners[:2])],homes[:2])
                codes=[x[0] for x in racers]
                if mode=='independent_updates':
                    if codes != [0,0]:
                        return failed('Two independent updates were not both accepted.')
                    reads=clients(kind,[args('lookup',k) for k in race_keys],[homes[2],homes[3]])
                    if any(rc!=0 or owners[i] not in body or owners[1-i] in body for i,(rc,body) in enumerate(reads)):
                        return failed('A fresh client could not retrieve both distinct persisted changes.')
                    findings.append({'both_updates_accepted':True,'both_updates_read_by_fresh_clients':True})
                    continue
                if codes.count(0)!=1:
                    if codes.count(0)==2: return failed('Both clients accepted the same exclusive operation.')
                    raise Inconclusive('Neither client accepted the operation. Check the public interface and test inputs.')
                win=codes.index(0)
                if problem := conflict_problem(kind,racers[1-win]):
                    return failed(problem)
                observed=clients(kind,[args('lookup',k1)],homes[2:3])[0]
                if observed[0]!=0 or owners[win] not in observed[1] or owners[1-win] in observed[1]:
                    return failed('An independent client did not observe exactly the winning claim.')
                other=clients(kind,[args('claim',k2,owners[2])],[homes[1-win]])[0]
                confirmed=clients(kind,[args('lookup',k2)],[homes[win]])[0]
                if other[0] or confirmed[0] or owners[2] not in confirmed[1] or owners[win] in confirmed[1]:
                    return failed('After contention, the loser could not claim a free resource or the winner could not read it.')
                findings.append({'winner':win+1,'read_by_third_client':True,'other_key_confirmed':True,
                                 'both_clients_continued':True,'clear_conflict':True})
            finally:
                if server is not None:
                    server.terminate()
                    try: server.wait(timeout=1)
                    except subprocess.TimeoutExpired: server.kill();server.wait()
    return {'status':'passed','mode':mode,'clients':2,'rounds':3,'observed':findings}


if __name__=='__main__':
    import resource
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    resource.setrlimit(resource.RLIMIT_FSIZE,(2**20,2**20))
    try: result=probe(Path('/candidate'), sys.argv[1])
    except InvalidDeclaration as error:
        result={'status':'inconclusive','reason':str(error)[:580],'error_code':'INVALID_SHARED_DECLARATION',
                'mode':sys.argv[1], 'clients':0,'rounds':0}
    except (Inconclusive,ValueError,KeyError,IndexError,TypeError,OSError,subprocess.TimeoutExpired) as error:
        result={'status':'inconclusive','reason':str(error)[:360],'clients':0,'rounds':0}
    print(json.dumps(result,ensure_ascii=True))
