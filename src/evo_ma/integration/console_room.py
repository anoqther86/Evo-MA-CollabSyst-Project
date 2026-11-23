"""Interactive group-room commands. Blocking backend calls never run on the input thread."""
import queue
import threading
import time
import os
from pathlib import Path

from .console_bridge import validate_material
from .console_events import GroupFeed, debug_lines, status_lines
from .console_files import check_download, fetch_delivery, fetch_staged
from .console_private import open_private_window


HELP = (
    "/start · start the next task      /attach PATH · add a material for that task",
    "Type a group question, or /ask TEXT. To change the work, use /update TEXT.",
    "/answer TEXT · answer the team   /explain TEXT · ask them to clarify",
    "/dm MEMBER · open a private window   /members · see the four members",
    "/accept · sign this version      /reject REASON · return it for revision",
    "/revise NUMBER REASON · return one file   /continue · advance unsigned",
    "/files [TASK] · save delivery    /open · open its folder    /staged [TASK] · save available drafts",
    "/status · time and who's up      /debug · work details   /exit · leave",
)
CLOSED = {"SIGNED", "CONTINUED_UNSIGNED"}
BUSY = {"PLANNING", "WORKING"}


class Room:
    def __init__(self, bridge, group, *, downloads, write, delegate=False, repo=None):
        self.bridge, self.group = bridge, group
        self.downloads, self.write, self.repo = Path(downloads), write, repo
        self.delegate = delegate
        self.feed = GroupFeed()
        self.state = {}
        self.tasks = queue.Queue()
        self.running = set()
        self.epoch = 0
        self.last_poll = 0.0
        self.last_poll_error = None
        self.materials = []
        self.offers = {}
        self.tried = set()
        self.need_resume = False
        self.after_work = None
        self.waking = None
        self.leave = False

    def job(self, key, work, done, *, visible=True):
        if key in self.running:
            if visible:
                self.write("That request is already in progress.")
            return False
        self.running.add(key)
        def run():
            try:
                result = work()
                self.tasks.put((key, done, result, None))
            except Exception as exc:
                self.tasks.put((key, done, None, exc))
        threading.Thread(target=run, daemon=True).start()
        return True

    def tick(self, now=None):
        while True:
            try:
                key, done, result, error = self.tasks.get_nowait()
            except queue.Empty:
                break
            self.running.discard(key)
            if key == "work":
                self.epoch += 1
            if error:
                if key != "poll" or self.last_poll_error != str(error):
                    self.write(f"Room: {error}")
                if key == "poll":
                    self.last_poll_error = str(error)
                elif key.startswith("save:"):
                    self.write("Use /files to retry the download.")
            else:
                if key == "poll":
                    self.last_poll_error = None
                done(result)
            if key == "work" and self.after_work is not None and "work" not in self.running:
                deferred,self.after_work = self.after_work,None
                deferred()
            if self.need_resume and "work" not in self.running:
                self.need_resume = False
                self.work("resume")
        now = time.monotonic() if now is None else now
        interval = 4 if self.state.get("status") in BUSY else 8
        if now - self.last_poll > interval and "poll" not in self.running:
            self.last_poll = now
            epoch = self.epoch
            self.job("poll", lambda: self.bridge.call("status", self.group),
                     lambda s: self.observe(s) if epoch == self.epoch else None, visible=False)

    def observe(self, state):
        order = lambda s: (s.get("task_number",0), len(s.get("events",[])))
        if self.state and order(state) < order(self.state):
            return
        self.state = state
        packet = state.get("delivery") or {}
        receipt = packet.get("delivery_id")
        path = self.offers.get(receipt)
        for line in self.feed.observe(state, download=str(path) if path else None):
            self.write(line)
        if receipt and not path and receipt not in self.tried and state["status"] in {"AWAITING_HUMAN","SIGNED"}:
            self.save(state)
        if state.get("pending_updates") and "work" not in self.running:
            stamp = (state["run_id"], len(state.get("events", [])), state.get("status"))
            if self.waking != stamp:
                self.waking = stamp
                self.work("resume")
        elif not state.get("pending_updates"):
            self.waking = None

    def save(self, state, *, staged=False):
        if staged or not state.get("delivery"):
            self.job("drafts:"+state["run_id"], lambda: fetch_staged(self.bridge,self.group,state,self.downloads),
                     lambda path: self.write(f"Submitted versions saved in {path}"))
            return
        receipt = state["delivery"]["delivery_id"]
        self.tried.add(receipt)
        def saved(path):
            self.offers[receipt] = path
            if (self.state.get("delivery") or {}).get("delivery_id") == receipt:
                self.observe(self.state)
            else:
                self.write(f"Task {state['task_number']} files saved in {path}")
        self.job("save:"+receipt, lambda: fetch_delivery(self.bridge,self.group,state,self.downloads), saved)

    def work(self, command, *args, follow=False, on_success=None):
        def done(state):
            if on_success:
                on_success()
            self.observe(state)
            if follow and state["status"] in BUSY:
                self.work("resume")
        if "work" in self.running and command in {"reply","review-delivery"}:
            if self.after_work is None:
                self.after_work = lambda: self.work(command,*args,follow=follow,on_success=on_success)
                self.write("Your response is queued for this exact question or delivery.")
            else:
                self.write("A response to the current request is already queued.")
            return False
        launched = self.job("work", lambda: self.bridge.call(command,self.group,*args), done)
        if launched:
            self.epoch += 1
        return launched

    def files(self, argument, staged=False):
        if not self.state.get("run_id"):
            raise ValueError("Start the first task to see its files.")
        if not argument or argument == str(self.state.get("task_number")):
            state = self.state
            known = self.offers.get((state.get("delivery") or {}).get("delivery_id"))
            if known and not staged:
                try:
                    check_download(known,state["delivery"])
                except ValueError:
                    self.save(state)
                    return
                self.write(str(known))
                for n,ref in enumerate(state["delivery"]["files"],1):
                    self.write(f"{n}. {ref['name']} (v{ref['version']})")
            else:
                self.save(state, staged=staged)
        elif argument.isdecimal() and 0 < int(argument) <= self.state["tasks_started"]:
            def selected(history):
                self.save(history["runs"][int(argument)-1],staged=staged)
            self.job("history",lambda:self.bridge.call("export",self.group),selected)
        else:
            raise ValueError("Use a task number that this group has already started.")

    def command(self, line):
        line = line.strip()
        if not line:
            return
        verb, _, arg = line.partition(" ")
        arg = arg.strip()
        state = self.state
        status = state.get("status")
        question = state.get("question") or {}
        packet = state.get("delivery") or {}
        receipt = packet.get("delivery_id")
        rid = state.get("run_id")
        if not line.startswith("/"):
            verb, arg = ("/answer" if status == "WAITING_HUMAN" else "/ask"), line
        verb = verb.lower()
        if verb == "/help":
            for entry in HELP:
                self.write(entry)
        elif verb == "/exit":
            if self.running - {"poll"}:
                self.write("A request is still running. You can keep typing. Use /exit after it returns.")
            else:
                self.leave = True
        elif verb in {"/status", "/debug"}:
            def describe(fresh):
                self.observe(fresh)
                for entry in (status_lines if verb == "/status" else debug_lines)(fresh):
                    self.write(entry)
            self.job("inspect",lambda:self.bridge.call("status",self.group),describe)
        elif verb == "/members":
            for a in state["actors"]:
                self.write(f"{a['actor_id']} · {a['name']}" + (" (Leader)" if a["actor_id"] == state["leader_id"] else ""))
        elif verb == "/dm":
            members = {a["actor_id"] for a in state["actors"]}
            if arg not in members:
                raise ValueError("Choose a member: " + ", ".join(sorted(members)))
            open_private_window(self.group,arg,run_id=rid,repo_root=self.repo)
            self.write(f"Private window opened for {arg}. Type /close there to return.")
        elif verb == "/attach":
            if "work" in self.running or status not in {"CREATED", *CLOSED}:
                raise ValueError("Attach files before starting the next task.")
            if not arg:
                raise ValueError("Use /attach followed by the file path.")
            path = validate_material(arg)
            if any(p.name.casefold()==path.name.casefold() for p in self.materials):
                raise ValueError("An attachment with that filename is already queued.")
            self.materials.append(path)
            self.write(f"Attached to the next task: {path.name}")
        elif verb == "/start":
            if status not in {"CREATED", *CLOSED}:
                raise ValueError("The current task needs your decision before another can start.")
            if state.get("task_count") and state["tasks_started"] >= state["task_count"]:
                raise ValueError("This group has completed its task queue.")
            args = [part for path in self.materials for part in ("--material",str(path))]
            if self.delegate:
                args.append("--delegate-routine")
            if self.work("start",*args,on_success=self.materials.clear):
                self.write(f"Starting task {state['tasks_started']+1}. You can keep chatting.")
        elif verb in {"/ask","/chat"}:
            if not arg:
                raise ValueError("Type the question you want to ask the group.")
            def spoken(turn):
                fresh = dict(self.state)
                chat = {r["id"]:r for r in fresh.get("chat",[])}
                chat[turn["id"]] = turn
                fresh["chat"] = list(chat.values())
                self.observe(fresh)
            self.job("chat",lambda:self.bridge.call("chat",self.group,"--message",arg),spoken)
        elif verb in {"/answer","/explain"}:
            if status != "WAITING_HUMAN" or not question:
                raise ValueError("There is no pending team question. Use /ask to start a conversation.")
            if not arg:
                raise ValueError(f"Add your text after {verb}.")
            self.work("reply","--request-id",question["request_id"],
                      "--answer" if verb=="/answer" else "--explain",arg,follow=verb=="/answer")
        elif verb == "/update":
            if not rid or status in {*CLOSED,"TIMED_OUT","REJECTED"} or not arg:
                raise ValueError("Use /update TEXT during an open task.")
            def updated(row):
                self.write(f"Your instruction was sent to {row['recipient']}.")
                self.need_resume = True
            self.job("update",lambda:self.bridge.call("update",self.group,"--run-id",rid,"--message",arg),updated)
        elif verb in {"/files","/staged"}:
            self.files(arg,staged=verb=="/staged")
        elif verb == "/open":
            folder = self.offers.get(receipt)
            if not folder:
                raise ValueError("Use /files to download this task's delivery first.")
            if os.name == "nt":
                os.startfile(folder)
            self.write(f"Delivery folder: {folder}")
        elif verb in {"/accept","/reject","/revise","/continue"}:
            unsigned = verb=="/continue"
            if not rid or status in CLOSED or (not unsigned and (status!="AWAITING_HUMAN" or not receipt)):
                raise ValueError("There is no current offer to sign or return.")
            if verb=="/accept" and receipt not in self.offers:
                raise ValueError("Wait for the verified local files, or use /files to retrieve them first.")
            if verb=="/accept":
                check_download(self.offers[receipt],packet)
            if unsigned and status not in {"TIMED_OUT","BLOCKED","AWAITING_HUMAN","REJECTED"}:
                raise ValueError("Use /continue only on an offered or stopped task.")
            decision = {"/accept":"approve", "/reject":"reject", "/revise":"revise", "/continue":"continue-unsigned"}[verb]
            options = []
            if verb=="/revise":
                number, _, arg = arg.partition(" ")
                docs = packet["documents"]
                if not number.isdecimal() or not 1 <= int(number) <= len(docs):
                    raise ValueError("Use /revise FILE_NUMBER REASON. Files are numbered in the order shown.")
                options.extend(["--target-ref",docs[int(number)-1]["target_selector"]])
            if verb in {"/reject","/revise"}:
                if not arg.strip():
                    raise ValueError("Include what is wrong and what you want changed.")
                options.extend(["--feedback",arg.strip()])
            if self.work("review-delivery","--run-id",rid,"--delivery-id",receipt or state["partial_id"],
                         "--decision",decision,*options) and verb in {"/reject","/revise"}:
                self.write("Returning your feedback to the team for revision and independent review.")
        elif verb=="/resume":
            self.work("resume")
        else:
            self.write("Unknown command. Type /help.")
