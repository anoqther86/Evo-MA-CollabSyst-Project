"""Windows-friendly front door for the instructor-defined classroom team."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import sys
import threading
import time
import unicodedata
from uuid import uuid4

from .console_bridge import ConsoleBridge, discover_scenarios
from .console_events import FolderLine, safe_line, web_access_summary
from .console_room import Room
from .packet_layout import task_order, standalone


def choose(prompt, labels, read=input, write=print, *, default=None):
    for n,label in enumerate(labels,1):
        write(f"  {n}. {safe_line(label)}")
    while True:
        value = read(prompt).strip()
        if not value and default is not None:
            return default
        if value.isdecimal() and 1 <= int(value) <= len(labels):
            return int(value)-1
        write(f"Enter a number from 1 to {len(labels)}.")


def _clipboard_text():
    import ctypes
    from ctypes import wintypes
    api, memory = ctypes.windll.user32, ctypes.windll.kernel32
    api.GetClipboardData.restype = wintypes.HANDLE
    memory.GlobalLock.argtypes = [wintypes.HANDLE]
    memory.GlobalLock.restype = ctypes.c_void_p
    memory.GlobalUnlock.argtypes = [wintypes.HANDLE]
    if not api.OpenClipboard(None):
        return ""
    try:
        handle = api.GetClipboardData(13)  # CF_UNICODETEXT
        pointer = memory.GlobalLock(handle) if handle else None
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            memory.GlobalUnlock(handle)
    finally:
        api.CloseClipboard()


class Terminal:
    """On Windows, retain the unfinished input when a group message appears."""
    def __init__(self):
        self.windows_console = os.name == "nt" and sys.stdin.isatty() and sys.stdout.isatty()
        self.links_enabled = sys.stdout.isatty()
        if self.links_enabled and os.name == "nt":
            import ctypes
            import msvcrt
            from ctypes import wintypes
            handle = wintypes.HANDLE(msvcrt.get_osfhandle(sys.stdout.fileno()))
            mode = wintypes.DWORD()
            kernel = ctypes.windll.kernel32
            self.links_enabled = bool(kernel.GetConsoleMode(handle, ctypes.byref(mode)) and
                                      kernel.SetConsoleMode(handle, mode.value | 0x0004))
        self.buffer = ""
        self.prompt = "you> "
        self.composing = False
        self.cursor = 0
        self.drawn = 0
        self.commands = queue.Queue()
        self.previous = []
        self.index = 0
        if not self.windows_console:
            threading.Thread(target=self._read_stream, daemon=True).start()

    def _read_stream(self):
        for line in sys.stdin:
            self.commands.put(line.rstrip("\r\n"))
        self.commands.put(None)

    def _erase(self):
        if self.windows_console:
            sys.stdout.write("\r" + " "*self.drawn + "\r")
            self.drawn = 0

    def _draw(self):
        if not self.windows_console:
            return
        def width(c):
            return 2 if unicodedata.east_asian_width(c) in {"W","F"} else 1
        budget = max(1,shutil.get_terminal_size().columns-len(self.prompt)-2)
        start, end, used = self.cursor, self.cursor, 0
        while start and used+width(self.buffer[start-1]) <= budget:
            start -= 1
            used += width(self.buffer[start])
        left = self.prompt+self.buffer[start:self.cursor].replace("\n", "↵")
        while end<len(self.buffer) and used+width(self.buffer[end]) <= budget:
            used += width(self.buffer[end])
            end += 1
        sys.stdout.write(self.prompt+self.buffer[start:end].replace("\n", "↵")+"\r"+left)
        sys.stdout.flush()
        self.drawn = len(self.prompt)+used

    def write(self, line):
        self._erase()
        if isinstance(line, FolderLine) and self.links_enabled:
            print(line.terminal_text(), flush=True)
        else:
            print(safe_line(line), flush=True)
        self._draw()

    def feedback_mode(self, enabled):
        if enabled != self.composing:
            self._erase()
            self.composing = enabled
            self.prompt = "feedback> " if enabled else "you> "
            self._draw()

    def next(self):
        if self.windows_console:
            import msvcrt
            while msvcrt.kbhit():
                char = msvcrt.getwch()
                if char == "\x03":
                    raise KeyboardInterrupt
                self._erase()
                if char in {"\x00","\xe0"}:
                    key = msvcrt.getwch()
                    if key in {"H","P"} and self.previous:
                        self.index = max(0,min(len(self.previous), self.index+(-1 if key=="H" else 1)))
                        self.buffer = self.previous[self.index] if self.index<len(self.previous) else ""
                        self.cursor = len(self.buffer)
                    elif key=="K":
                        self.cursor=max(0,self.cursor-1)
                    elif key=="M":
                        self.cursor=min(len(self.buffer),self.cursor+1)
                    elif key in {"G","O"}:
                        self.cursor=0 if key=="G" else len(self.buffer)
                    elif key=="S":
                        self.buffer=self.buffer[:self.cursor]+self.buffer[self.cursor+1:]
                elif char in {"\r","\n"}:
                    print(self.prompt+self.buffer.replace("\n", "↵"))
                    value,self.buffer = self.buffer,""
                    self.cursor=0
                    if value:
                        self.previous.append(value)
                    self.index=len(self.previous)
                    self._draw()
                    return value
                elif char in {"\b","\x7f"} and self.cursor:
                    self.buffer = self.buffer[:self.cursor-1]+self.buffer[self.cursor:]
                    self.cursor -= 1
                elif char == "\x16":
                    text = _clipboard_text().splitlines()
                    lines = text if self.composing else text[:1]
                    value = "\n".join("".join(c for c in line if c.isprintable()) for line in lines)
                    self.buffer=self.buffer[:self.cursor]+value+self.buffer[self.cursor:]
                    self.cursor+=len(value)
                elif char in {"\x1b","\x15"}:
                    self.buffer=""
                    self.cursor=0
                elif char.isprintable():
                    self.buffer=self.buffer[:self.cursor]+char+self.buffer[self.cursor:]
                    self.cursor+=1
                self._draw()
            return ""
        try:
            return self.commands.get_nowait()
        except queue.Empty:
            return ""


def _group_id(name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}",name) or ".." in name:
        raise ValueError("Choose a group ID containing only letters, numbers, dashes or underscores.")
    return name


def setup(bridge, storage, read=input, write=print):
    write("Team Chat")
    mode = choose("Choose [1-3]: ", ["New team from a teacher packet", "Reopen a group", "Quit"],read,write)
    if mode == 2:
        return None
    registry = storage / "groups"
    if mode == 1:
        records = []
        if registry.is_dir():
            for item in sorted(registry.glob("*.json"),key=lambda p:p.stat().st_mtime,reverse=True)[:20]:
                try:
                    records.append(json.loads(item.read_text(encoding="utf-8")))
                except (ValueError,OSError):
                    continue
        labels = [f"{r['scenario']} · {r['group']}" for r in records]
        idx = choose("Open: ", [*labels, "Enter a group ID"],read,write) if records else 0
        if idx == len(records):
            group,delegate = _group_id(read("Group ID: ").strip()),False
        else:
            group,delegate = _group_id(records[idx]["group"]),records[idx]["delegate"]
        return group,delegate,bridge.call("status",group)
    supplied = read("Paste the teacher ZIP, scenario folder or task file path: ")
    choices = discover_scenarios(supplied,storage/"packets")
    names = [p.name for p in choices]
    labels = [str(p) if names.count(p.name)>1 else p.name for p in choices]
    idx = choose("Select the scenario: ",labels,read,write) if len(choices)>1 else 0
    folder = choices[idx]
    tasks = task_order(p.name for p in folder.iterdir() if p.is_file())
    write("Scenario · "+safe_line(folder.name))
    delegate = choose("Working mode: ",["Ask me when a decision matters",
                                         "Team decides routine details; I sign deliveries"],read,write)==1
    default_access = 1 if standalone(tasks[0]) else 0
    access = choose(f"Web search [1-2, Enter for {default_access+1}]: ",
                    ["Allow web search when the task needs outside sources",
                     "Disable web search for this group"], read, write, default=default_access)
    source_mode = ("web", "local_only")[access]
    group = "group-"+time.strftime("%m%d-%H%M%S")+"-"+uuid4().hex[:4]
    write("Creating the team members from the teacher's prompts…")
    try:
        state = bridge.call("create",group,str(folder),"--source-mode",source_mode)
    except ValueError as exc:
        if "Who is responsible for leading" not in str(exc):
            raise
        write(str(exc))
        leader = read("Leader's actor ID: ").strip()
        state = bridge.call("create",group,str(folder),"--source-mode",source_mode,"--leader-id",leader)
    registry.mkdir(parents=True,exist_ok=True)
    (registry/(group+".json")).write_text(json.dumps({"group":group,"scenario":folder.name,"delegate":delegate}),
                                          encoding="utf-8")
    return group,delegate,state


def main():
    repo = Path(__file__).resolve().parents[3]
    checkout = hashlib.sha256(str(repo).encode()).hexdigest()[:12]
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home()/".local"/"share")
    storage = local/"EvoCollab"/"TeamChat"/checkout
    downloads = Path.home()/"Downloads"/"EvoCollab"
    bridge = ConsoleBridge(repo)
    try:
        while True:
            try:
                group_info = setup(bridge,storage)
                break
            except (ValueError,OSError) as exc:
                print(safe_line(str(exc)))
        if group_info is None:
            return 0
        group,delegate,state = group_info
        print("Group chat · /members shows the team. Type /help for all commands.")
        if access := web_access_summary(state):
            print(access)
        if state.get("status")=="CREATED":
            print("Use /start when ready. If the task has reference files, add them first with /attach PATH.")
        terminal = Terminal()
        room = Room(bridge,group,downloads=downloads,write=terminal.write,delegate=delegate,repo=repo)
        room.observe(state)
        eof = False
        while not room.leave:
            room.tick()
            terminal.feedback_mode(room.editing_feedback)
            command = terminal.next()
            if command is None:
                eof = True
            if command:
                try:
                    room.command(command)
                except (ValueError,OSError) as exc:
                    terminal.write(str(exc))
            if eof and not room.running - {"poll"}:
                break
            time.sleep(.04)
        print()
        return 0
    except (EOFError,KeyboardInterrupt):
        print("\nRoom closed. Use Reopen a group to return.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
