#!/usr/bin/env python3
"""v4.2 fresh research and same-task human recovery, sharing 50 official HTTP calls.

Reuses the published public tasks and bounded application controller. The old
campaign source, immutable images, ledgers and outputs are never modified.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
from pathlib import Path
import sys


sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate_role_b_v4_application_repair as application
from evo_ma.agents.researcher.proposal_audit import AUDIT_VERSION

ROOT = Path("/home/aurora/evocollab-sandbox/reports/role-b-v42-research-recovery")
IMAGE = Path("/home/aurora/evocollab-sandbox/images/role-b-research-recovery-v42-r6-python311.sif")
PROFILE = "research-recovery-v42"
LEDGER = Path("/home/aurora/evocollab-sandbox/role-b-research-recovery-v42-control/research-recovery-v42-pro.json")
DATASET = application.REPO / "fixtures/dev_eval/role_b_v42_research_recovery"
_old_frozen_state = application.frozen_state
_old_cases = application.cases


class ResearchRecoveryRun(application.ApplicationRun):
    def tools(self, reply):
        name = reply["payload"]["tool_name"]
        if name == "search.fetch":
            from research_source_registry import restore_source_registry
            restore_source_registry(self.search, self.task, self.context)
        fingerprint = self.fingerprint()
        stamp = deepcopy(reply.get("resume_state", {}).get("proposal_audit"))
        if self.public["role"] == "researcher" and name == "files.write":
            text = reply["payload"]["arguments"].get("content")
            if not isinstance(text, str) or not isinstance(stamp, dict):
                raise ValueError("Audited report content and acceptance stamp are required.")
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if (stamp.get("verdict") != "pass" or stamp.get("report_sha256") != digest
                    or stamp.get("requirements_fingerprint") != fingerprint
                    or stamp.get("critic_version") != AUDIT_VERSION
                    or not isinstance(stamp.get("source_fingerprint"), str)
                    or len(stamp["source_fingerprint"]) != 64):
                raise ValueError("Audit acceptance is not bound to these report bytes and requirements.")
        super().tools(reply)
        if self.public["role"] == "researcher" and name == "files.write":
            result = self.context["observations"][-1]["payload"]
            if result.get("ok"):
                if hashlib.sha256(self.report_bytes()).hexdigest() != stamp["report_sha256"]:
                    raise ValueError("Written bytes differ from the accepted audit.")
                # Only this accepted role output may produce a trusted tool receipt.
                result["data"]["validated_proposal_audit"] = stamp
                application.old.write_json(self.directory / f"step-{self.steps:02d}-tool.json", result)


def frozen_state():
    result = _old_frozen_state()
    result["files"].update({str(p.relative_to(application.REPO)): application.old.digest(p.read_bytes())
        for p in sorted(DATASET.rglob("*")) if p.is_file() and "__pycache__" not in p.parts})
    return result


def cases():
    result = _old_cases()
    optional = DATASET / "public/transfer_case.json"
    if optional.is_file():
        case = application.old.read_json(optional)
        if case["case_id"] in result:
            raise ValueError("New cases cannot replace the published public cases.")
        result[case["case_id"]] = case
    return result


def configure():
    application.ROOT, application.IMAGE = ROOT, IMAGE
    application.PROFILE, application.LEDGER = PROFILE, LEDGER
    application.SCOPE = "group:role-b-v42-research-recovery"
    application.IMPORT_ROOTS = (ROOT,)
    application.ApplicationRun = ResearchRecoveryRun
    application.frozen_state, application.cases = frozen_state, cases


def main(argv=None):
    configure()
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--seed-research-from" in argv:
        from source_seed_research_v42 import main as seed_main
        return seed_main(argv, app=application, runner_type=ResearchRecoveryRun, freeze=frozen_state)
    if "--retry-provider" in argv or "--retry-audit" in argv:
        from provider_recovery_v42 import main as retry_main
        return retry_main(argv, app=application, runner_type=ResearchRecoveryRun, freeze=frozen_state)
    return application.main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
