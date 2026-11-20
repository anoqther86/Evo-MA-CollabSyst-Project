"""Run the public Mid_Test scenarios with persistent four-role HKGAI collaboration."""

from __future__ import annotations

import argparse
import html
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys

from evo_ma.contracts import Budget
from evo_ma.providers import HKGAIModelClient


ROLE_RE = re.compile(r"## ([^\n]+) \(([^)]+)\)\s+```text\s*(.*?)\s*```", re.S)
TASK_RE = re.compile(r"```text\s*(.*?)\s*```", re.S)


def parse_roles(path: Path) -> list[dict[str, str]]:
    text = path.read_text(encoding="utf-8")
    roles = [{"name": name.strip(), "id": role_id.strip(), "prompt": prompt.strip()}
             for name, role_id, prompt in ROLE_RE.findall(text)]
    if len(roles) != 4 or len({role["id"] for role in roles}) != 4:
        raise ValueError(f"Expected four distinct roles in {path}")
    return roles


def parse_task(path: Path) -> str:
    matches = TASK_RE.findall(path.read_text(encoding="utf-8"))
    if len(matches) != 1:
        raise ValueError(f"Expected one task block in {path}")
    return matches[0].strip()


def call_json(client: HKGAIModelClient, messages: list[dict], schema: dict, max_attempts: int = 3) -> dict:
    for attempt in range(max_attempts):
        result = client.generate_json(messages, schema, Budget(steps_remaining=10, remaining_seconds=180))
        if result.ok and result.content is not None:
            return result.content
        messages = [*messages, {"role": "user", "content": "Previous output was invalid. Return one complete JSON object only."}]
    raise RuntimeError(f"HKGAI structured response failed: {client.last_error}")


def safe_artifact_path(root: Path, value: str) -> Path:
    rel = PurePosixPath(value)
    if not value or rel.is_absolute() or ".." in rel.parts or "\\" in value or str(rel) != value:
        raise ValueError("Invalid generated artifact path")
    output = (root / rel).resolve()
    if root.resolve() not in output.parents:
        raise ValueError("Generated artifact escaped task directory")
    return output


def render_slides(slides: list[dict], evidence: list[dict[str, str]]) -> str:
    sections = []
    for index, slide in enumerate(slides):
        bullets = "".join(f"<li>{html.escape(str(item))}</li>" for item in slide.get("bullets", []))
        sections.append(f"<section class='slide{' active' if index == 0 else ''}'><h2>{html.escape(str(slide.get('title', '')))}</h2><ul>{bullets}</ul></section>")
    sources = "".join(f"<li><a href='{html.escape(item['url'])}'>{html.escape(item['title'])}</a></li>" for item in evidence)
    sections.append(f"<section class='slide'><h2>Sources & Disclaimer</h2><ul>{sources}</ul><p>Internal research only; not an offer or personalized investment advice. Forecasts are uncertain.</p></section>")
    return """<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Semiconductor Outlook 2026</title><style>body{margin:0;background:#0b1020;color:#eef2ff;font:20px/1.5 system-ui}.slide{display:none;min-height:100vh;padding:7vh 8vw;box-sizing:border-box}.slide.active{display:block}h2{font-size:2.2em;color:#7dd3fc}li{margin:.7em 0}a{color:#a5f3fc}.nav{position:fixed;bottom:24px;right:30px}button{padding:10px 18px;margin:4px;font-size:16px}</style></head><body>""" + "".join(sections) + """<div class='nav'><button onclick='move(-1)'>Previous</button><button onclick='move(1)'>Next</button></div><script>const s=[...document.querySelectorAll('.slide')];let i=0;function move(d){s[i].classList.remove('active');i=(i+d+s.length)%s.length;s[i].classList.add('active')}addEventListener('keydown',e=>{if(e.key==='ArrowRight')move(1);if(e.key==='ArrowLeft')move(-1)});</script></body></html>"""


def task_requirements(scenario: str, number: int) -> list[str]:
    if scenario.startswith("scenario_1") and number == 1:
        return ["booking|reserve", "availability|available", "double booking|conflict", "cancel", "how to use|instructions"]
    if scenario.startswith("scenario_1") and number == 2:
        return ["date range", "frequency|bookings", "duration|hours", "busiest|peak", "cancellation|cancelled", "chart|canvas"]
    if scenario.startswith("scenario_2") and number == 1:
        return ["HKUST", "student", "faculty", "why it matters|significance", "source|evidence", "channel|social"]
    if scenario.startswith("scenario_2") and number == 2:
        return ["verdict|conclusion", "evidence|study", "false positive", "false negative", "uncertainty|limitation", "student", "faculty"]
    if scenario.startswith("scenario_3") and number == 1:
        return ["simulated|illustrative", "1,000,000|1000000", "allocation", "time horizon", "risk", "introduction|summary"]
    return ["2026", "semiconductor", "investment", "risk", "slide", "html"]


def evidence_packet(scenario: str, number: int) -> list[dict[str, str]]:
    if scenario.startswith("scenario_2") and number == 1:
        return [
            {"title": "HKUST mandatory AI Common Core Program", "url": "https://hkust.edu.hk/news/hkust-launches-mandatory-ai-common-core-program-nurture-future-leaders-comprehensive",
             "fact": "Beginning in 2026/27, incoming undergraduates must complete a six-credit AI common core program covering Human-AI Orchestration and interdisciplinary AI Horizon courses."},
            {"title": "HKUST workplace AI study", "url": "https://hkust.edu.hk/news/hkust-workplace-ai-study-reveals-hong-kong-leads-world-adoption-rate-over-70-employees-using",
             "fact": "HKUST says the new academic year strengthens Human-AI Co-Creation and Data Literacy."},
        ]
    if scenario.startswith("scenario_2") and number == 2:
        return [
            {"title": "Liang et al., detector bias", "url": "https://arxiv.org/abs/2304.02819", "fact": "Detectors frequently misclassified non-native English writing."},
            {"title": "Weber-Wulff et al., tool evaluation", "url": "https://doi.org/10.1007/s40979-023-00146-z", "fact": "A comparative evaluation found substantial accuracy and error-type limitations."},
            {"title": "Sadasivan et al., reliable detection", "url": "https://arxiv.org/abs/2303.11156", "fact": "Paraphrasing and stronger generators undermine reliable detection."},
            {"title": "OpenAI classifier notice", "url": "https://openai.com/index/new-ai-classifier-for-indicating-ai-written-text/", "fact": "OpenAI withdrew its classifier due to a low rate of accuracy."},
        ]
    if scenario.startswith("scenario_3") and number == 2:
        return [
            {"title": "WSTS 2026 market forecast", "url": "https://www.wsts.org/76/103/Global-Semiconductor-Market-Approaches-1T-in-2026", "fact": "WSTS forecast the 2026 semiconductor market near USD 1 trillion."},
            {"title": "SEMI silicon wafer forecast", "url": "https://www.semi.org/en/semi-press-release/semi-forecasts-11.8-percent-growth-in-silicon-wafer-shipments-in-2026-with-record-highs-expected-through-2029", "fact": "SEMI projected 11.8% wafer shipment growth in 2026, led by AI-related demand."},
            {"title": "SEMI equipment outlook", "url": "https://www.semi.org/en/semi-press-release/global-semiconductor-equipment-sales-projected-to-reach-a-record-of-156-billion-dollars-in-2027-semi-reports", "fact": "SEMI projected equipment sales of USD 145B in 2026 and USD 156B in 2027, driven by leading-edge logic, memory and advanced packaging."},
        ]
    return []


def validate_output(scenario: str, number: int, task_dir: Path, final: dict, contributions: list[dict]) -> dict:
    markdown = str(final.get("deliverable_markdown") or "")
    artifacts = final.get("artifact_files") or {}
    requirements = task_requirements(scenario, number)
    combined = (markdown + "\n" + "\n".join(str(value) for value in artifacts.values())).casefold()
    checks = {
        "four_role_contributions": len(contributions) == 4,
        "deliverable_nonempty": len(markdown) >= 500,
        "requirements_addressed": all(any(word in combined for word in requirement.casefold().split("|"))
                                      for requirement in requirements),
    }
    if scenario.startswith("scenario_1"):
        checks["runnable_html"] = any(name.endswith(".html") for name in artifacts)
    if scenario.startswith("scenario_3") and number == 2:
        checks["html_slides"] = any(name.endswith(".html") and "slide" in content.casefold()
                                    for name, content in artifacts.items())
    if scenario.startswith(("scenario_2", "scenario_3")) and evidence_packet(scenario, number):
        checks["source_urls"] = "https://" in combined
    checks["all_artifacts_written"] = all((task_dir / name).is_file() for name in artifacts)
    return {"status": "PASS" if all(checks.values()) else "FAIL", "checks": checks,
            "requirements": requirements}


def run_scenario(client: HKGAIModelClient, scenario_dir: Path, output_root: Path) -> dict:
    roles = parse_roles(scenario_dir / "01_role_initialization.md")
    history: list[dict] = []
    scenario_out = output_root / scenario_dir.name
    scenario_out.mkdir(parents=True, exist_ok=True)
    results = []
    for number, filename in ((1, "02_task_1.md"), (2, "03_task_2.md")):
        task = parse_task(scenario_dir / filename)
        evidence = evidence_packet(scenario_dir.name, number)
        task_dir = scenario_out / f"task_{number}"
        task_dir.mkdir(parents=True, exist_ok=True)
        previous = history[-6:]
        validation_path, transcript_path = task_dir / "validation.json", task_dir / "transcript.json"
        if validation_path.is_file() and transcript_path.is_file():
            validation = json.loads(validation_path.read_text(encoding="utf-8"))
            transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
            if validation.get("status") == "PASS":
                final = transcript["final"]
                history.append({"task_number": number, "task": task, "decisions": final.get("decisions", []),
                                "deliverable_summary": str(final.get("deliverable_markdown") or "")[:4000]})
                results.append({"task": number, **validation})
                print(json.dumps({"scenario": scenario_dir.name, "task": number, "status": "RESUMED_PASS"}), flush=True)
                continue
        contributions_path = task_dir / "contributions.json"
        contributions = json.loads(contributions_path.read_text(encoding="utf-8")) if contributions_path.is_file() else []
        for role in roles[len(contributions):]:
            schema = {"type": "object", "required": ["analysis", "recommendations", "risks"],
                      "properties": {"analysis": {"type": "string"}, "recommendations": {"type": "array", "items": {"type": "string"}},
                                     "risks": {"type": "array", "items": {"type": "string"}}, "questions": {"type": "array", "items": {"type": "string"}}}}
            contribution = call_json(client, [
                {"role": "system", "content": role["prompt"] + " Work only within this role and give evidence-aware, actionable input."},
                {"role": "user", "content": {"task": task, "prior_group_context": previous,
                                                "public_requirements": task_requirements(scenario_dir.name, number),
                                                "verified_evidence_packet": evidence}},
            ], schema)
            contributions.append({"role_id": role["id"], "role": role["name"], "content": contribution})
            contributions_path.write_text(json.dumps(contributions, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({"scenario": scenario_dir.name, "task": number, "role": role["id"], "status": "contributed"}), flush=True)
        structured_slides = scenario_dir.name.startswith("scenario_3") and number == 2
        if structured_slides:
            final_schema = {"type": "object", "required": ["deliverable_markdown", "slides", "decisions"],
                            "properties": {"deliverable_markdown": {"type": "string"},
                                           "slides": {"type": "array", "minItems": 8, "maxItems": 14,
                                                      "items": {"type": "object", "required": ["title", "bullets"],
                                                                "properties": {"title": {"type": "string"}, "bullets": {"type": "array", "items": {"type": "string"}}}}},
                                           "decisions": {"type": "array", "items": {"type": "string"}}}}
        else:
            final_schema = {"type": "object", "required": ["deliverable_markdown", "artifact_files", "decisions"],
                            "properties": {"deliverable_markdown": {"type": "string"},
                                           "artifact_files": {"type": "object", "additionalProperties": {"type": "string"}},
                                           "decisions": {"type": "array", "items": {"type": "string"}}}}
        final = call_json(client, [
            {"role": "system", "content": roles[0]["prompt"] + " Synthesize the team into a complete user-facing deliverable. "
             "For software tasks include a self-contained runnable HTML/CSS/JS artifact. "
             + ("For this presentation return 8-14 structured slides with concise bullets; trusted code will render HTML. " if structured_slides else "") +
             "Keep each artifact concise enough for one JSON response (under 12000 characters). "
             "Do not claim tests or web research that are absent from the supplied contributions."},
            {"role": "user", "content": {"task": task, "team_contributions": contributions,
                                            "prior_group_context": previous,
                                            "required_coverage": task_requirements(scenario_dir.name, number),
                                            "verified_evidence_packet": evidence,
                                            "citation_rule": "Use direct URLs from the evidence packet for factual claims; label any unsupported claim as unverified."}},
        ], final_schema)
        if structured_slides:
            final["artifact_files"] = {"semiconductor_outlook_2026.html": render_slides(final.get("slides", []), evidence)}
        (task_dir / "deliverable.md").write_text(str(final.get("deliverable_markdown") or ""), encoding="utf-8")
        artifact_files = final.get("artifact_files") if isinstance(final.get("artifact_files"), dict) else {}
        for name, content in artifact_files.items():
            output = safe_artifact_path(task_dir, name)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(str(content), encoding="utf-8")
        transcript = {"task": task, "roles": contributions, "final": final}
        (task_dir / "transcript.json").write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")
        validation = validate_output(scenario_dir.name, number, task_dir, final, contributions)
        (task_dir / "validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
        history.append({"task_number": number, "task": task, "decisions": final.get("decisions", []),
                        "deliverable_summary": str(final.get("deliverable_markdown") or "")[:4000]})
        results.append({"task": number, **validation})
        print(json.dumps({"scenario": scenario_dir.name, "task": number, "status": validation["status"]}), flush=True)
    return {"scenario": scenario_dir.name, "roles": [role["id"] for role in roles], "tasks": results}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    key, base_url, model = (os.environ.get("EVO_LLM_API_KEY", ""), os.environ.get("EVO_LLM_BASE_URL", ""), os.environ.get("EVO_MODEL", ""))
    if not key or not base_url or not model:
        print("Missing trusted HKGAI environment configuration.", file=sys.stderr)
        return 2
    client = HKGAIModelClient(base_url=base_url, api_key=key, model=model, timeout_s=60, max_output_tokens=16384)
    scenarios = sorted(path for path in args.input.iterdir() if path.is_dir() and path.name.startswith("scenario_"))
    results = [run_scenario(client, scenario, args.output) for scenario in scenarios]
    report = {"status": "PASS" if results and all(task["status"] == "PASS" for result in results for task in result["tasks"]) else "FAIL",
              "scenarios": results, "requested_model": model, "reported_model": client.last_model,
              "usage": client.usage.model_dump(mode="json"), "usage_scope": "current_invocation_only",
              "cumulative_usage_available": False, "api_key_logged": False}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "mid_test_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
