"""Read the requested HTML output inside the same network-isolated application sandbox."""
from contextlib import closing
import hashlib
from html.parser import HTMLParser
import http.client
import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import tempfile
import time
from urllib.parse import urlsplit


LIMIT = 512 * 1024
VISIBLE_METRICS = r"""(() => {
  const fields = [], numeric = /^(?:[+-]?(?:\d+|\d*\.\d+)%?|\d+:\d{2}|(?:\d+(?:\.\d+)?\s*(?:hours?|hrs?|h|minutes?|mins?|m)\s*)+)$/i;
  const seen = el => el.checkVisibility({visibilityProperty:true, opacityProperty:true});
  const text = el => (el.innerText || '').trim().replace(/\s+/g, ' ');
  function add(label, value) {
    if (label.length && label.length <= 100 && /[\p{L}]/u.test(label) && numeric.test(value) && fields.length < 160)
      fields.push([label.replace(/[:=]\s*$/, '').trim(), value]);
  }
  for (const el of Array.from(document.body.querySelectorAll('*')).slice(0,4096)) {
    if (!seen(el)) continue;
    const parts = Array.from(el.childNodes).map(n =>
      n.nodeType===3 ? n.textContent.trim() : n.nodeType===1 && seen(n) ? text(n) : '').filter(Boolean);
    if (parts.length===2 && numeric.test(parts[0])!==numeric.test(parts[1])) {
      numeric.test(parts[0]) ? add(parts[1],parts[0]) : add(parts[0],parts[1]);
    }
    if (el.tagName==='TR' && el.cells.length>=2 && el.querySelector('td')) {
      const headings = el.closest('table')?.querySelector('tr');
      const row = text(el.cells[0]);
      if (headings !== el && headings?.cells.length===el.cells.length && !numeric.test(row)) {
        for (let i=1; i<el.cells.length; i++) if (seen(el.cells[i]) && seen(headings.cells[i]))
          add(row+' / '+text(headings.cells[i]),text(el.cells[i]));
      }
    }
  }
  return [document.readyState,location.href,document.body.innerText.slice(0,65536),fields];
})()"""


class UnverifiedSurface(ValueError):
    """The verifier could not observe what a user sees."""


_UNITS = r"hours?|hrs?|h|minutes?|mins?|m"
_QUANTITY = r"\d+(?:\.\d+)?"


def scalar(text):
    return re.fullmatch(rf"(?:[+-]?{_QUANTITY}%?|\d+:\d{{2}}|(?:{_QUANTITY}\s*(?:{_UNITS})\s*)+)", text, re.I)


def duration_minutes(text, label):
    """Normalize the unit printed by the interface, or a unit in its column heading."""
    text = text.strip().lower()
    if re.fullmatch(r"\d+:[0-5]\d", text):
        hours, minutes = map(int, text.split(":"))
        return hours * 60 + minutes
    if re.fullmatch(_QUANTITY, text):
        if float(text) == 0:
            return 0
        unit = re.search(rf"\b({_UNITS})\b", label, re.I)
        return float(text) * (60 if unit[1].lower().startswith("h") else 1) if unit else None
    if re.fullmatch(rf"(?:{_QUANTITY}\s*(?:{_UNITS})\s*)+", text, re.I):
        return sum(float(amount) * (60 if unit.startswith("h") else 1)
                   for amount, unit in re.findall(rf"({_QUANTITY})\s*({_UNITS})\s*", text))
    return None


def created_interval(spec):
    """Infer minutes from the real creation command or its named API fields."""
    args = spec["create_args"]
    data = (spec.get("create_http") or {}).get("body") or {}
    clock = re.compile(r"(?:^|[=T ])([01]\d|2[0-3]):([0-5]\d)(?::00)?(?:Z)?$")
    if data:
        def time_field(stems):
            return [str(v) for k, v in data.items()
                    if re.fullmatch(rf"(?:{stems})(?:_?time|_?at)?", k, re.I)]
        starts, ends = time_field("start|from|begin"), time_field("end|to|until|finish")
        if len(starts) == len(ends) == 1:
            args = [starts[0], ends[0]]
    times = [int(m[1])*60+int(m[2]) for arg in args if (m := clock.search(arg))]
    if len(times) == 2 and times[1] > times[0]:
        return times[1] - times[0]
    return None


def net_measurements(text, page, entity):
    """Read identifiable reserved durations, never peak times or cancellation totals."""
    fields = list(page.get("metric_fields", []))
    for line in text.splitlines():
        if "\t" not in line and (match := re.fullmatch(r"\s*([^:=]{1,100})\s*[:=]\s*(.+?)\s*",line)):
            fields.append(match.groups())
    if not page:
        headers = []
        for line in text.splitlines():
            cells = [s.strip() for s in re.split(r"\t+|\s*\|\s*| {2,}",line.strip(" |"))]
            if len(cells) > 1 and entity:
                if cells[0].casefold() == entity.casefold() and len(cells) == len(headers):
                    fields.extend((entity+" / "+heading, value) for heading,value in zip(headers[1:],cells[1:]))
                elif all(re.search(r"[A-Za-z]", s) for s in cells) and not any(scalar(s) for s in cells):
                    headers = cells
    values = {}
    for title, raw in fields:
        group, sep, label = title.casefold().rpartition(" / ")
        if sep and (not entity or group != entity.casefold()):
            continue
        if re.search(r"\b(?:cancel\w*|gross|histor\w*|average|mean|peak|busiest|rate|percent\w*|start|end|opening|capacity|available)\b",label):
            continue
        if not re.search(r"\b(?:duration|reserved time|time reserved|booked time|time booked|occupancy time|total time|hours?|hrs?|minutes?|mins?)\b",label):
            continue
        minutes = duration_minutes(raw, label)
        if minutes is not None:
            values.setdefault(title.casefold(),set()).add(minutes)
    return {title:sorted(amounts) for title,amounts in values.items()}


class PlainHTML(HTMLParser):
    """Conservative fallback for plain, unstyled server-rendered HTML."""

    def __init__(self):
        super().__init__()
        self.needs_browser = False
        self.hidden = 0
        self.parts = []
        self.fields = []
        self.elements = []
        self.table_headers = []
        self.table_row = []
        self.table_cell = None

    def handle_starttag(self, tag, attrs):
        if tag=="table":
            self.table_headers = []
        elif tag=="tr":
            self.table_row = []
        elif tag in {"th","td"}:
            self.table_cell = []
        attrs = dict(attrs)
        if tag=="meta" and str(attrs.get("http-equiv","")).lower()=="refresh":
            self.needs_browser=True
        if tag in {"script","link","style","iframe","svg","canvas","details","template","noscript"} or any(
                key in {"style","hidden"} or key.startswith("on") for key in attrs):
            self.needs_browser = True
        if tag == "head":
            self.hidden += 1
        if tag not in {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}:
            self.elements.append((tag,[]))

    def handle_endtag(self, tag):
        if tag in {"th","td"} and self.table_cell is not None:
            if len(self.table_row)<64:
                self.table_row.append(" ".join(self.table_cell))
            self.table_cell = None
        elif tag=="tr" and self.table_row:
            if not self.table_headers:
                self.table_headers = self.table_row.copy()
            elif len(self.table_row)==len(self.table_headers):
                key = self.table_row[0]
                for heading,value in zip(self.table_headers[1:],self.table_row[1:]):
                    if key and heading and len(self.fields)<160 and scalar(value):
                        self.fields.append([key+" / "+heading,value])
        elif tag=="table":
            self.table_headers = []
        if tag == "head":
            self.hidden = max(0,self.hidden-1)
        if self.elements and self.elements[-1][0]==tag:
            _,children=self.elements.pop()
            if len(children)==2 and len(self.fields)<160:
                for title,value in (children,children[::-1]):
                    if any(c.isalpha() for c in title) and len(title)<=100 and scalar(value):
                        self.fields.append([title.rstrip(" :="),value])
            self._part(" ".join(children)[:128])

    def _part(self,text):
        if self.elements and text and len(self.elements[-1][1])<3:
            self.elements[-1][1].append(text[:128])

    def handle_data(self, value):
        if not self.hidden and value.strip():
            if self.table_cell is not None and len(self.table_cell)<16:
                self.table_cell.append(value.strip()[:128])
            self.parts.append(value.strip())
            self._part(value.strip())


def browser_text(exe, url, *, import_file=None, controls=None):
    # DevTools uses anonymous pipes; there is no listening debugging endpoint.
    with tempfile.TemporaryDirectory() as profile, tempfile.TemporaryFile() as errors:
        argv=[exe,"--remote-debugging-pipe","--disable-gpu","--in-process-gpu","--disable-software-rasterizer",
              "--renderer-process-limit=1","--num-raster-threads=1","--no-first-run","--disable-extensions",
              "--js-flags=--single-threaded","--enable-features=NetworkServiceInProcess",
              "--disable-threaded-animation","--disable-threaded-scrolling",
              "--disable-background-networking","--disable-dev-shm-usage","--disable-sync",
              "--user-data-dir="+profile,"about:blank"]
        cmd=["/bin/sh","-c",'exec 3<&0 4>&1; exec "$@" </dev/null >/dev/null',"cdp",*argv]
        proc=subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                              preexec_fn=lambda: os.sched_setaffinity(0,{min(os.sched_getaffinity(0))}))
        pending=b""; sequence=0; deadline=time.monotonic()+6
        def command(method, params, session=None):
            nonlocal sequence,pending
            sequence+=1
            request={"id":sequence,"method":method,"params":params}
            if session:
                request["sessionId"]=session
            proc.stdin.write(json.dumps(request).encode()+b"\0"); proc.stdin.flush()
            while time.monotonic()<deadline:
                if b"\0" in pending:
                    frame,pending=pending.split(b"\0",1)
                    message=json.loads(frame)
                    if message.get("id")==sequence:
                        if "error" in message:
                            raise UnverifiedSurface("Browser could not observe this page: "+str(message["error"])[:150])
                        return message["result"]
                    continue
                if not select.select([proc.stdout],[],[],max(0,deadline-time.monotonic()))[0]:
                    break
                chunk=os.read(proc.stdout.fileno(),65536)
                if not chunk:
                    break
                pending+=chunk
                if len(pending)>2*LIMIT:
                    raise UnverifiedSurface("Browser response exceeded the observation limit.")
            errors.seek(max(0, errors.seek(0,os.SEEK_END)-640))
            raise UnverifiedSurface("Browser did not return the page within the observation limit. "+
                                    errors.read(640).decode(errors="replace"))
        try:
            existing=command("Target.getTargets",{})["targetInfos"]
            target=next((row["targetId"] for row in existing if row["type"]=="page"),None)
            if not target:
                target=command("Target.createTarget",{"url":"about:blank"})["targetId"]
            session=command("Target.attachToTarget",{"targetId":target,"flatten":True})["sessionId"]
            nav=command("Page.navigate",{"url":url},session)
            if nav.get("errorText"):
                raise UnverifiedSurface("Browser could not reach the page: "+nav["errorText"])
            if import_file is not None:
                def evaluate(js, by_value=True):
                    result=command("Runtime.evaluate",{"expression":js,"returnByValue":by_value},session)
                    if result.get("exceptionDetails"):
                        raise UnverifiedSurface("The declared file or range controls were unavailable on the opened page.")
                    return result["result"]
                while time.monotonic()<deadline:
                    if evaluate("document.readyState==='complete' && location.href==="+json.dumps(url)).get("value"):
                        break
                    time.sleep(.03)
                selection=json.dumps(controls.get("file_input_id",""))
                element=evaluate("""(() => {
                  const id="""+selection+""", nodes=Array.from(document.querySelectorAll('input[type=file]'))
                    .filter(e => !e.disabled && e.checkVisibility() && (!id || e.id===id));
                  if(nodes.length!==1) throw Error('Choose one available file input');
                  return nodes[0];
                })()""", False)
                command("DOM.setFileInputFiles",{"objectId":element["objectId"],"files":[str(import_file)]},session)
                chosen=command("Runtime.callFunctionOn",{"objectId":element["objectId"],
                    "functionDeclaration":"function(){return this.files.length===1 && [this.files[0].name,this.files[0].size]}",
                    "returnByValue":True},session)["result"].get("value")
                if chosen!=[import_file.name,import_file.stat().st_size]:
                    raise UnverifiedSurface("The browser did not select the generated data file.")
                date_values=json.dumps(controls.get("date_inputs",{}))
                button=json.dumps(controls.get("apply_button_id",""))
                applied=evaluate("""(() => {
                  for(const [id,date] of Object.entries("""+date_values+""")) {
                    const e=document.getElementById(id);
                    if(!e || e.type!=='date' || e.disabled || !e.checkVisibility()) return false;
                    e.value=date; if(e.value!==date) return false;
                    for(const kind of ['input','change']) e.dispatchEvent(new Event(kind,{bubbles:true}));
                  }
                  const id="""+button+""";
                  if(id) {
                    const e=document.getElementById(id);
                    if(!e || !e.matches('button,input[type=button],input[type=submit]') || e.disabled || !e.checkVisibility()) return false;
                    e.click();
                  }
                  return true;
                })()""")
                if applied.get("value") is not True:
                    raise UnverifiedSurface("The browser could not operate the selected date controls or apply button.")
            # Wait for the loaded page and for a short spell of stable visible output.
            last=None; since=0
            while time.monotonic()<deadline:
                response=command("Runtime.evaluate",{"expression":VISIBLE_METRICS,
                    "returnByValue":True},session)
                value=response.get("result",{}).get("value")
                if isinstance(value,list) and len(value)==4 and value[0]=="complete" and value[1]==url and value[2]:
                    if last==value[2] and time.monotonic()-since>.20:
                        if import_file is not None:
                            expected=json.dumps(controls.get("date_inputs",{}))
                            held=evaluate("Object.entries("+expected+").every(([id,date])=>document.getElementById(id)?.value===date)")
                            if held.get("value") is not True:
                                raise UnverifiedSurface("The date inputs changed before the imported data finished rendering.")
                        return value[2],value[3]
                    if last!=value[2]:
                        last,since=value[2],time.monotonic()
                time.sleep(.06)
            raise UnverifiedSurface("Browser did not reach a stable visible page.")
        except (OSError, KeyError, json.JSONDecodeError) as exc:
            raise UnverifiedSurface("Browser could not inspect the rendered page: "+str(exc)) from exc
        finally:
            if proc.poll() is None:
                try:
                    proc.stdin.write(b'{"id":0,"method":"Browser.close"}\0')
                    proc.stdin.flush()
                except OSError:
                    pass
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait()
            proc.stdin.close(); proc.stdout.close()


def browser_executable():
    return next((p for p in ["/usr/bin/chromium-headless-shell","/usr/bin/chromium","/usr/bin/google-chrome"]
                 if Path(p).is_file()),None)


def import_html(page, store, name, controls):
    executable=browser_executable()
    if not executable:
        raise UnverifiedSurface("An isolated browser is needed for the delivered HTML file input.")
    if not page.is_file() or page.is_symlink() or page.stat().st_size>LIMIT:
        raise UnverifiedSurface("The delivered HTML could not be opened within the verification limit.")
    text,fields=browser_text(executable,page.as_uri(),import_file=store,controls=controls)
    return 0,text,{"type":"local_html_file","path":name,"reader":"browser_inner_text","metric_fields":fields,
        "sha256":hashlib.sha256(page.read_bytes()).hexdigest(),"input_sha256":hashlib.sha256(store.read_bytes()).hexdigest()}


def visible(body,url):
    if len(body)>LIMIT:
        raise UnverifiedSurface("HTML exceeds the bounded observation limit.")
    parser=PlainHTML(); parser.feed(body.decode("utf-8",errors="replace"))
    exe=browser_executable()
    if not exe:
        if not parser.needs_browser:
            return "\n".join(parser.parts),"plain_html",parser.fields
        raise UnverifiedSurface("This page requires rendering. Select the browser-equipped sandbox to inspect it.")
    text,fields=browser_text(exe,url)
    return text,"browser_inner_text",fields


def valid_path(value, http=False):
    if not isinstance(value,str) or not value or len(value)>500 or any(ord(c)<32 for c in value) or "\\" in value:
        return False
    if http:
        parsed=urlsplit(value)
        return value.startswith("/") and not value.startswith("//") and not (parsed.netloc or parsed.scheme or parsed.fragment)
    p=Path(value)
    return not p.is_absolute() and all(part not in (".","..") for part in value.split("/")) and ":" not in value


def generated(cwd,declared):
    if declared and not valid_path(declared):
        raise ValueError("Specify a relative regular HTML output within the reader workspace.")
    candidates=[cwd/declared] if declared else list(cwd.iterdir())
    pages=[]
    for path in candidates:
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(cwd.resolve()):
            continue
        with path.open("rb") as handle:
            prefix=handle.read(800).lstrip()
        if path.suffix.lower() in {".html",".htm"} or re.match(rb"(?:<!doctype\s+html|<html[\s>])",prefix,re.I):
            pages.append(path)
    if len(pages)>1 or (declared and not pages):
        raise UnverifiedSurface("Select the exact generated HTML path in read_path; the reader did not produce one unique page.")
    if not pages:
        return None
    path=pages[0]
    if path.stat().st_size>LIMIT:
        raise UnverifiedSurface("Generated HTML exceeds the bounded observation limit.")
    blob=path.read_bytes()
    text,reader,fields=visible(blob,path.as_uri())
    return text,{"type":"generated_html","path":str(path.relative_to(cwd)),
                 "sha256":hashlib.sha256(blob).hexdigest(),"reader":reader,"metric_fields":fields}


def http_read(argv, cwd, request_path, mutation=None):
    if not valid_path(request_path,http=True) or "{port}" not in argv:
        raise UnverifiedSurface("Give a loopback server command with {port} and its local request path.")
    if mutation and mutation["method"] not in {"POST","PUT","PATCH","DELETE"}:
        raise UnverifiedSurface("Select an ordinary HTTP mutation method.")
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1",0)); port=sock.getsockname()[1]
    cmd=[str(port) if item=="{port}" else item for item in argv]
    with tempfile.TemporaryFile() as logs:
        proc=subprocess.Popen(cmd,cwd=cwd,stdin=subprocess.DEVNULL,stdout=logs,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                if proc.poll() is not None:
                    logs.seek(0); return proc.returncode or 1,logs.read(4096).decode(errors="replace"),{}
                conn=http.client.HTTPConnection("127.0.0.1",port,timeout=1)
                try:
                    if mutation:
                        # Retry connection establishment only. A lost response cannot authorize a duplicate write.
                        conn.connect()
                        payload=mutation.get("body")
                        try:
                            conn.request(mutation["method"],request_path,body=json.dumps(payload).encode() if payload is not None else None,
                                         headers={"Content-Type":"application/json"})
                            response=conn.getresponse()
                            data=response.read(4097)
                        except (OSError,http.client.HTTPException) as exc:
                            raise UnverifiedSurface("The local mutation was sent but its response was unavailable.") from exc
                        status=response.status
                        return (0 if 200<=status<300 else 1),data[:4096].decode(errors="replace"),{
                            "type":"http_mutation","method":mutation["method"],"path_template":mutation["path"],
                            "path":request_path,"status":status}
                    conn.request("GET",request_path); response=conn.getresponse()
                    if response.status!=200:
                        return 1,f"Local application returned HTTP {response.status}.",{}
                    body=response.read(LIMIT+1)
                    if response.headers.get_content_type() not in ("text/html","application/xhtml+xml"):
                        raise UnverifiedSurface("The requested user page did not return an HTML document.")
                    url=f"http://127.0.0.1:{port}"+request_path
                    # Render the exact HTTP response already received for self-contained pages.
                    # Pages using scripts, assets or a base URL keep their live origin.
                    if not re.search(rb"<(?:script|base|link|iframe|object|embed)\b|\b(?:src|srcset|on\w+)\s*=|url\s*\(|@import|http-equiv",body,re.I):
                        with tempfile.TemporaryDirectory() as captured:
                            capture=Path(captured)/"response.html"
                            capture.write_bytes(body)
                            text,reader,fields=visible(body,capture.as_uri())
                    else:
                        text,reader,fields=visible(body,url)
                    return 0,text,{"type":"local_http","path":request_path,"status":200,
                                   "sha256":hashlib.sha256(body).hexdigest(),"reader":reader,"metric_fields":fields}
                except (ConnectionRefusedError,TimeoutError):
                    time.sleep(.07)
                finally:
                    conn.close()
            raise UnverifiedSurface("The application did not serve its declared local page in time.")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait()
