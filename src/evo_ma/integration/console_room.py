"""Interactive group-room commands. Blocking backend calls never run on the input thread."""
import queue
import threading
import time
import os
from pathlib import Path

from .console_bridge import validate_material
from .console_events import GroupFeed, debug_lines, file_inventory, override_lines, status_lines
from .console_files import check_download, current_packet, fetch_delivery, fetch_staged
from .console_private import open_private_window


HELP = (
    "/start [--no-web-search] · start the next task   /attach PATH · add an optional reference",
    "Type a group question, or /ask TEXT. To change the work, use /update TEXT.",
    "/answer TEXT · answer the team   /explain TEXT · ask them to clarify",
    "/dm MEMBER · open a private window   /members · see the four members",
    "/accept [TASK] · sign or inspect a stopped task   /confirm · sign the displayed override",
    "/reject REASON · return a formal offer for revision",
    "/revise NUMBER REASON · return one file   /continue · advance unsigned",
    "/files [TASK] · list files and retrieve available work   /open · open the selected folder",
    "/staged [TASK] · save all available versions   /resume · retry recoverable work",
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
        self.staged_folders = {}
        self.file_selection = None
        self.file_request = 0
        self.pending_override = None
        self.override_request = 0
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
        packet = current_packet(state)
        receipt = packet.get("delivery_id")
        if (self.file_selection and self.file_selection[2] == state.get("task_number")
                and receipt and receipt != current_packet(self.state).get("delivery_id")):
            self.file_selection = None
        self.state = state
        if self.pending_override and self.pending_override["run_id"] == state.get("run_id"):
            if receipt != self.pending_override["delivery_id"] or packet.get("status") != "AWAITING_OVERRIDE":
                self.pending_override = None
        path = self.offers.get(receipt)
        for line in self.feed.observe(state, download=str(path) if path else None):
            self.write(line)
        if receipt and not path and receipt not in self.tried:
            self.save(state)
        confirming_this_run = self.pending_override and self.pending_override["run_id"] == state.get("run_id")
        if state.get("pending_updates") and "work" not in self.running and not confirming_this_run:
            stamp = (state["run_id"], len(state.get("events", [])), state.get("status"))
            if self.waking != stamp:
                self.waking = stamp
                self.work("resume")
        elif not state.get("pending_updates"):
            self.waking = None

    def save(self, state, *, staged=False):
        packet = current_packet(state)
        if staged or not packet:
            def saved_drafts(path):
                self.staged_folders[state["run_id"]] = path
                self.write(f"Task {state['task_number']} available versions saved in {path}")
            self.job("drafts:"+state["run_id"], lambda: fetch_staged(self.bridge,self.group,state,self.downloads),
                     saved_drafts)
            return
        receipt = packet["delivery_id"]
        self.tried.add(receipt)
        def saved(path):
            self.offers[receipt] = path
            if current_packet(self.state).get("delivery_id") == receipt:
                self.observe(self.state)
            else:
                self.write(f"Task {state['task_number']} files saved in {path}")
            if self.pending_override and self.pending_override["delivery_id"] == receipt:
                self.override_prompt(path)
        self.job("save:"+receipt, lambda: fetch_delivery(self.bridge,self.group,state,self.downloads), saved)

    def work(self, command, *args, follow=False, on_success=None, on_result=None):
        def done(state):
            if on_success:
                on_success()
            self.observe(state)
            if on_result:
                on_result(state)
            if follow and state["status"] in BUSY:
                self.work("resume")
        if "work" in self.running and command in {"reply","review-delivery"}:
            if self.after_work is None:
                self.after_work = lambda: self.work(command,*args,follow=follow,on_success=on_success,on_result=on_result)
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
        self.file_request += 1
        sequence = self.file_request
        def show(state):
            if sequence != self.file_request:
                return
            packet = current_packet(state)
            for line in file_inventory(state, packet):
                self.write(line)
            if self.pending_override and (staged or self.pending_override["delivery_id"] != packet.get("delivery_id")):
                self.pending_override = None
            if not packet and not (state.get("staged_files") or state.get("exported_files")):
                self.file_selection = ("empty", state["run_id"], state["task_number"])
                return
            kind, key = ("staged", state["run_id"]) if staged or not packet else ("delivery", packet["delivery_id"])
            self.file_selection = (kind, key, state["task_number"])
            known = self.offers.get(packet.get("delivery_id"))
            if known and not staged:
                try:
                    check_download(known,packet)
                except ValueError:
                    self.save(state)
                    return
                self.write(str(known))
            else:
                self.save(state, staged=staged)
        if not argument or argument == str(self.state.get("task_number")):
            if self.state.get("status") in BUSY:
                self.job(f"inventory:{sequence}", lambda:self.bridge.call("status", self.group), show)
            else:
                show(self.state)
        elif argument.isdecimal() and 0 < int(argument) <= self.state["tasks_started"]:
            def selected(history):
                show({**history["runs"][int(argument)-1], "actors":history.get("actors", self.state.get("actors", []))})
            self.job(f"inventory:{sequence}",lambda:self.bridge.call("export",self.group),selected)
        else:
            raise ValueError("Use a task number that this group has already started.")

    def override_prompt(self, path):
        n = self.pending_override["task_number"]
        self.write(f"Read Task {n} in {path}. Use /open, then /confirm to sign these versions with the stated limitations.")

    def preview_override(self, state):
        packet = state.get("human_override_offer") or {}
        number = state["task_number"]
        if not packet.get("files"):
            self.write(f"Task {number} has no submitted customer deliverable to sign.")
            if state.get("staged_files"):
                self.write(f"Use /staged {number} to retrieve intermediate work.")
            return
        self.pending_override = {"run_id":state["run_id"],"task_number":number,
                                 "delivery_id":packet["delivery_id"],"packet":packet}
        for line in override_lines(state,packet):
            self.write(line)
        path = self.offers.get(packet["delivery_id"])
        if path:
            try:
                check_download(path,packet)
            except ValueError:
                path = None
        if path:
            self.override_prompt(path)
        elif "save:"+packet["delivery_id"] in self.running:
            self.write("Retrieving the files for inspection…")
        else:
            self.save(state)

    def confirm_override(self, note):
        selected = self.pending_override
        if selected is None:
            raise ValueError("Use /accept or /accept TASK to inspect a current version first.")
        rid,receipt = selected["run_id"],selected["delivery_id"]
        path = self.offers.get(receipt)
        if not path:
            raise ValueError("Wait for the verified files or use /files "+str(selected["task_number"])+".")
        check_download(path,selected["packet"])
        if "work" in self.running:
            raise ValueError("A task operation is finishing. Confirm again once it returns.")
        def signed(state):
            signoff = state.get("signoff") or {}
            if signoff.get("delivery_id") == receipt and signoff.get("run_id") == rid and signoff.get("status") == "SIGNED":
                if state.get("run_id") != rid:
                    self.write(f"Task {selected['task_number']} signed by requester with the recorded review limitations.")
            else:
                self.write("The requester signature could not be verified. Use /status before retrying.")
        args = ["--feedback",note] if note else []
        if self.work("review-delivery","--run-id",rid,"--delivery-id",receipt,
                     "--decision","accept-current",*args,on_result=signed):
            self.pending_override = None

    def command(self, line):
        line = line.strip()
        if not line:
            return
        verb, _, arg = line.partition(" ")
        arg = arg.strip()
        state = self.state
        status = state.get("status")
        question = state.get("question") or {}
        packet = current_packet(state)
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
            if arg and arg != "--no-web-search":
                raise ValueError("Use /start or /start --no-web-search.")
            if status not in {"CREATED", *CLOSED}:
                raise ValueError("The current task needs your decision before another can start.")
            if state.get("task_count") and state["tasks_started"] >= state["task_count"]:
                raise ValueError("This group has completed its task queue.")
            args = [part for path in self.materials for part in ("--material",str(path))]
            if arg:
                args.append("--no-web-search")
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
            if self.pending_override:
                folder = self.offers.get(self.pending_override["delivery_id"])
            elif self.file_selection:
                kind, key, number = self.file_selection
                if kind == "empty":
                    self.write(f"Task {number} has no available files to open. Use /files for its latest inventory.")
                    return
                folder = (self.staged_folders if kind == "staged" else self.offers).get(key)
            else:
                folder = self.offers.get(receipt)
            if not folder:
                raise ValueError("Use /files or /files TASK to retrieve the selected delivery first.")
            if os.name == "nt":
                os.startfile(folder)
            self.write(f"Delivery folder: {folder}")
        elif verb == "/confirm":
            self.confirm_override(arg)
        elif verb == "/accept" and arg and arg != str(state.get("task_number")):
            if not arg.isdecimal() or not 1 <= int(arg) < state.get("tasks_started",0):
                raise ValueError("Use /accept or /accept TASK with an issued task number.")
            self.pending_override = None
            self.override_request += 1
            sequence = self.override_request
            index = int(arg)-1
            def inspect_prior(history):
                if self.override_request != sequence:
                    return
                prior = history["runs"][index]
                if prior["status"] == "SIGNED":
                    self.write(f"Task {index+1} is already signed. Use /files {index+1} to see its delivery.")
                else:
                    self.preview_override(prior)
            self.job(f"inspect-task-{sequence}",lambda:self.bridge.call("export",self.group),inspect_prior)
        elif verb == "/accept" and (state.get("human_override_offer") or status in {"BLOCKED","TIMED_OUT","CONTINUED_UNSIGNED"}):
            self.override_request += 1
            self.pending_override = None
            self.preview_override(state)
        elif verb in {"/accept","/reject","/revise","/continue"}:
            self.override_request += 1
            self.pending_override = None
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
            selected_receipt = receipt
            if unsigned:
                selected_receipt = (state.get("delivery") or {}).get("delivery_id") or state["partial_id"]
            if self.work("review-delivery","--run-id",rid,"--delivery-id",selected_receipt,
                         "--decision",decision,*options) and verb in {"/reject","/revise"}:
                self.write("Returning your feedback to the team for revision and independent review.")
        elif verb=="/resume":
            self.work("resume")
        else:
            self.write("Unknown command. Type /help.")
