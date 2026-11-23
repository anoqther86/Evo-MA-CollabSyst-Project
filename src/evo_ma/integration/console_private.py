"""Open a separate one-to-one chat with a teacher-defined team member."""
import argparse
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys


if __package__ in (None, ""):
    # The Windows child launches this exact checkout without installing it globally.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


_HELP = (
    "Type a question to this member.\n"
    "/status           Show this member's current orders\n"
    "/change [text]    Share a specific change with the active task\n"
    "/close            Close this private window"
)
_CLOSED = {"SIGNED", "REJECTED", "CONTINUED_UNSIGNED", "TIMED_OUT"}


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value) or ".." in value:
        raise ValueError("Choose a valid group, member or conversation ID.")
    return value


def open_private_window(group, actor, *, thread="main", run_id=None, repo_root=None):
    """Open an independent terminal with its own input, output and conversation."""
    repo = Path(repo_root or Path(__file__).resolve().parents[3]).resolve()
    script = repo / "src" / "evo_ma" / "integration" / "console_private.py"
    command = [sys.executable, str(script), "--group", _id(group), "--actor", _id(actor),
               "--thread", _id(thread)]
    if run_id:
        command.extend(["--run-id", _id(run_id)])
    if os.name == "nt":
        return subprocess.Popen(command, cwd=repo, creationflags=subprocess.CREATE_NEW_CONSOLE, close_fds=True)
    terminal = None
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        terminal = shutil.which("x-terminal-emulator") or shutil.which("xterm")
    if terminal:
        return subprocess.Popen([terminal, "-e", *command], cwd=repo, start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    raise ValueError("Open a second terminal and run:\n" + shlex.join(command))


def _plain(value):
    # Provider text is displayed in a terminal. Strip terminal control characters.
    return "".join(c for c in str(value) if c in "\n\t" or c.isprintable())


def _owned(state, actor):
    return [order for order in state.get("orders", []) if order.get("actor_id") == actor]


def _status(state, actor, write):
    number = state.get("task_number")
    if number is None:
        write("The group is ready. The first task has not started.")
        return
    write(f"Task {number} · {state.get('status', 'pending')}")
    orders = _owned(state, actor)
    if not orders:
        write("This member has no work order for the current task.")
    for order in orders:
        write(_plain(f"  {order['id']} · {order['status']} · {order.get('activity') or order['goal']}"))


class _Close(Exception):
    pass


def _input(read, prompt):
    text = read(prompt).strip()
    if text.casefold() in {"/close", "/quit", "/exit"}:
        raise _Close
    return text


def _share(bridge, group, actor, thread, task, text, read, write):
    state = bridge.call("status", group)
    current = state.get("run_id")
    if not current or state["status"] in _CLOSED:
        write("There is no open task for a change.")
        return
    if task and current != task:
        write("The group has moved to another task. Open a private window from the current task to share a change.")
        return
    amendment = text or _input(read, "Exact text to share with the task > ")
    if not amendment:
        return
    owned = [o for o in _owned(state, actor) if o.get("status") == "queued"
             and o.get("outputs") and o.get("capability") != "review"]
    order = owned[0]["id"] if len(owned) == 1 else None
    if len(owned) > 1:
        for item in owned:
            write(_plain(f"  {item['id']} · {item['goal']}"))
        order = _input(read, "Own order ID, or Enter to ask the leader > ")
        if order and order not in {o["id"] for o in owned}:
            write("That order is unavailable. Use /change to choose another.")
            return
    write(_plain(f"Share with Task {state.get('task_number', '')}: {amendment}"))
    if _input(read, "Send this exact change? [y/N] > ").casefold() not in {"y", "yes"}:
        write("Change cancelled.")
        return
    args = ["--agent", actor, "--thread", thread, "--run-id", current,
            "--message", "Please consider this change to the current work.", "--work-change", amendment]
    if order:
        args.extend(["--work-order", order])
    reply = bridge.call("private", group, *args)
    if reply.get("answer"):
        write(_plain(f"{actor} > {reply['answer']}"))
    change = reply.get("change", {})
    if change.get("status") == "QUEUED":
        who = actor if change.get("route") == "direct" else state["leader_id"]
        write(_plain(f"Task {state['task_number']} received your change for {who}."))
    else:
        write("No change receipt was returned. Check group status before resending.")


def private_chat(bridge, group, actor, *, thread="main", run_id=None, read=input, write=print):
    """Conversation UI. Closing this loop never stops or advances the group."""
    write(f"Private chat · {actor} · {group} / {thread}")
    write("Questions stay in this conversation. Use /change to share an instruction with the task.")
    write("Type /help for commands or /close to leave.")
    while True:
        try:
            message = _input(read, "You > ")
            if not message:
                continue
            command, *arguments = message.split(maxsplit=1)
            if command.casefold() == "/help":
                write(_HELP)
            elif command.casefold() == "/status":
                _status(bridge.call("status", group), actor, write)
            elif command.casefold() == "/change":
                _share(bridge, group, actor, thread, run_id, arguments[0] if arguments else "", read, write)
            elif command.startswith("/"):
                write("Unknown private command. Type /help.")
            else:
                reply = bridge.call("private", group, "--agent", actor, "--thread", thread,
                                    "--message", message, "--include-status")
                write(_plain(f"{actor} > {reply['answer']}"))
        except (_Close, EOFError, KeyboardInterrupt):
            return
        except (ValueError, OSError) as exc:
            write(_plain(str(exc)))


def main():
    from evo_ma.integration.console_bridge import ConsoleBridge

    parser = argparse.ArgumentParser(description="Private member chat")
    for name in ("group", "actor", "thread", "run-id"):
        parser.add_argument("--" + name, type=_id, required=name in {"group","actor"},
                            default="main" if name == "thread" else None)
    args = parser.parse_args()
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW(f"Private chat | {args.actor} | {args.group}")
    private_chat(ConsoleBridge(), args.group, args.actor, thread=args.thread, run_id=args.run_id)


if __name__ == "__main__":
    main()
