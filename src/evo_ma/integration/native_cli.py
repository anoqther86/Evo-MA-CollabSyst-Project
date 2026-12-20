"""The team CLI for new instructor rosters. Archived sessions keep their original reader."""
import re
import time

from evo_ma.cli import load_json, run_exit_code
from .native_exports import returned_file
from .native_team import NativeTeam, digest, documents, read
from .public_files import _archive, _save, download_file
from .roster_identity import LeaderClarificationRequired, recognize_roster
from .scenarios import build_scenario
from .session_cli import _read, _read_attachment
from .task_intake import read_task_pack, read_task_prompt


def status(team, *, history=False):
    state=read(team.path)
    view=team.view(state,history=history)
    view["pending_updates"] = False
    if state["runs"]:
        r=state["runs"][-1]
        view["partial_id"]=digest([r["run_id"],r["staged_files"]])
        if (r.get("deadline") or state["deadline"]) <= team.work_time(r) and view["status"] not in {"SIGNED","REJECTED","CONTINUED_UNSIGNED","COMPOSING_FEEDBACK"}:
            view["status"]="TIMED_OUT"
            view.pop("waiting_for",None)
        if view["status"] not in {"SIGNED","REJECTED","CONTINUED_UNSIGNED","TIMED_OUT"}:
            view["pending_updates"] = bool(team.pending_instructions(r)) and not view.get("feedback_draft")
    return view


def private(team,args):
    from .native_private import private as handle_private
    return handle_private(team,args)


def _download_packet(team, state, receipt):
    packet = state["receipts"].get(receipt)
    if packet:
        return packet
    # Stopped work can be inspected before the requester decides whether to sign.
    # Recompute eligibility from this snapshot rather than promoting a staged file.
    for run in team.view(state, history=True).get("runs", []):
        candidate = run.get("human_override_offer")
        if candidate and candidate["delivery_id"] == receipt:
            return candidate
    raise ValueError("This delivery is no longer available. Check the current file versions.")


def dispatch(args, settings):
    team=NativeTeam(settings,args.session)
    cmd=args.team_command
    if cmd=="create":
        if args.private_agent or args.researcher_implementation:
            raise ValueError("Create the instructor roster as a group. For a private conversation use team private --agent ACTOR_ID.")
        if args.max_recoveries is not None and args.max_recoveries!=args.max_revisions:
            raise ValueError("Use --max-revisions to set the limit for each of internal and requester revisions.")
        actors=build_scenario(args.session, args.profile, roster=args.roster, profile_file=args.profile_file)["actors"]
        try:
            roster=recognize_roster(actors,leader_id=args.leader_id)
        except LeaderClarificationRequired:
            if args.mode!="live" or not settings.api_key:
                raise
            from .model import TrustedModelClient
            roster=recognize_roster(actors,model=TrustedModelClient(settings,team.ledger_path))
        queue=[read_task_prompt(f) for f in (args.task_file or [])]
        if args.task_pack:
            queue=read_task_pack(args.task_pack, args.profile)
        result=team.create(roster,queue,args.task_count,args.session_seconds,
                           args.mode,args.source_mode or "local_only",args.max_revisions,args.max_clarifications)
    elif cmd in {"start","post"}:
        materials={}
        for path in args.material:
            if path.name in materials:
                raise ValueError("Use distinct material names")
            materials[path.name]=_read_attachment(path)
        script=load_json(args.case)["decisions"] if args.case else None
        if cmd=="post":
            if any((args.author,args.report,args.source_run,args.revision_of,args.run_entry,args.require_reviewed_code,
                    args.code_accept,args.on_stall)):
                raise ValueError("Use a classroom work order and its acceptance criteria for this operation.")
            goal=_read(args.goal_file) if args.goal_file else args.goal
            if args.accept:
                goal += "\nRequester acceptance criteria:\n"+"\n".join(args.accept)
            result=team.start(goal=goal,materials=materials,script=script,run_id=args.run_id,
                              timeout_seconds=args.timeout_seconds,learn_memory=args.learn_memory is not False,
                              no_web_search=args.no_web_search)
        else:
            result=team.start(materials=materials,script=script,delegate_routine=args.delegate_routine,
                              no_web_search=args.no_web_search)
    elif cmd=="resume":
        result=team.resume()
    elif cmd=="status":
        result=status(team)
        if args.watch:
            import sys
            while result["status"] in {"PLANNING","WORKING"}:
                print(f'{result["status"]} | {result["remaining_seconds"]}s | '+", ".join(
                    f'{o["actor_id"]}: {o["id"]}' for o in result.get("orders",[]) if o["status"]!="done")[:160],
                    file=sys.stderr,flush=True)
                time.sleep(1)
                result=status(team)
    elif cmd=="compose":
        message = _read(args.message_file) if args.message_file else (args.message or "")
        return team.compose(args.run_id,args.action,args.draft_id,message,base_ref=args.base_ref), 0
    elif cmd=="update":
        result=team.update(args.run_id,_read(args.message_file) if args.message_file else args.message,args.update_id,
                           base_ref=args.base_ref)
    elif cmd=="reply":
        result=team.reply(args.request_id,_read(args.answer_file) if args.answer_file else args.answer,args.explain)
    elif cmd=="private":
        result=private(team,args)
    elif cmd=="chat":
        from .room_conversation import ask
        result=ask(team,_read(args.message_file) if args.message_file else args.message)
    elif cmd=="git":
        if args.provenance != "human":
            raise ValueError("Only the human requester can decide Git operations.")
        if args.decision == "prepare":
            if args.action_hash is not None:
                raise ValueError("Use prepare without an action hash.")
        elif not re.fullmatch("[0-9a-f]{64}", args.action_hash or ""):
            raise ValueError("Provide the full action hash from Git prepare.")
        return team.git_release(args.run_id, args.decision, args.action_hash), 0
    elif cmd=="review-delivery":
        result=team.review_delivery(args.run_id,args.delivery_id,args.decision,args.feedback or "",args.target_ref)
        if args.decision=="accept-current" and result.get("signoff",{}).get("delivery_id")==args.delivery_id:
            return result,0
    elif cmd=="export":
        state=read(team.path)
        if getattr(args, "evidence_dir", None):
            from .native_record import save
            if args.delivery_id or args.download_dir:
                raise ValueError("Choose an evidence archive or an individual delivery.")
            return save(team, state, args.evidence_dir), 0
        if args.delivery_id or args.download_dir:
            if not args.delivery_id or not args.download_dir:
                raise ValueError("Specify both --delivery-id and --download-dir")
            packet = _download_packet(team,state,args.delivery_id)
            files={ref["name"]:team.archived_file(ref)["text"] for ref in packet["files"]}
            result={"status":packet["status"],"documents":documents(packet["files"]),
                    "saved_to":_save(args.download_dir,"delivery-"+args.delivery_id+".zip",_archive(files))}
            if packet.get("acceptance_mode") == "human_override":
                result.update(delivery_id=args.delivery_id, acceptance_mode=packet["acceptance_mode"],
                              missing=packet["missing"], warnings=packet["warnings"])
        else:
            result=team.view(state,history=True)
    elif cmd=="artifact":
        state=read(team.path)
        ref=returned_file(state,args.artifact_id,args.version)
        row=team.archived_file(ref)
        result={"ref":ref,"files":{ref["name"]:row["text"]}}
        if args.download_dir:
            result={"ref":ref,"saved_to":download_file(args.download_dir,result)}
    else:
        raise ValueError("Unsupported team command")
    return result,run_exit_code(result)
