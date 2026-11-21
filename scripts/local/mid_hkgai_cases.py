"""Build six instructor-grounded Role B assessments from locally saved material.

Only the role goal, acceptance, source bodies and assigned review artifact belong
in model inputs. The control verdicts and scoring notes stay with the evaluator.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "docs/reports/midterm_offline_20261119/verification/probes.json"
REPORT = ROOT / "docs/reports/mid_hkgai_v44/cases"
ASSIGNMENTS = REPORT / "role-b-assignments.json"
SQLITE_INPUT = ROOT / "docs/reports/role_b_live_comparison_20261119/inputs/sqlite_writer_contention/researcher/input.json"
ROLE_MAP = [("lead", "qa"), ("reporter", "fact_checker"), ("research", "risk")]
ACCEPTANCE = "Every material assertion in this role brief must be supported within the scope of its own attached source passage."
AS_OF = "2026-11-21"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def teacher_records(directory):
    directory = Path(directory)
    files = sorted(p for p in directory.rglob("*.md") if "__MACOSX" not in p.parts)
    by_name = {p.relative_to(directory).as_posix(): p for p in files}
    previous = {row["path"]: row["sha256"] for row in read_json(BASELINE)["input_manifest"]}
    if set(previous) != set(by_name):
        raise ValueError("Expected all ten instructor Markdown documents from the previous screening.")
    return by_name, [
        {"path": name, "sha256": digest(path.read_bytes()), "baseline_sha256": previous[name]}
        for name, path in by_name.items()
    ]


def role_prompts(path):
    raw = path.read_text(encoding="utf-8-sig")
    roles = re.findall(r"## ([^\n]+?) \((\w+)\)\s+```text\n(.*?)\n```", raw, re.S)
    if len(roles) != 4:
        raise ValueError(f"Expected four instructor role prompts in {path.name}.")
    return {role: {"name": name, "prompt": prompt} for name, role, prompt in roles}


def snapshot(url, title, text, body_kind, provenance, origin):
    return dict(url=url, title=title, text=text, body_kind=body_kind,
                provenance=provenance, origin=origin, sha256=digest(text.encode()))


def synthetic(case_id, title, text):
    return snapshot(f"https://example.org/mid-test/{case_id}", title,
                    "Controlled educational fixture. All records below are simulated.\n" + text,
                    "synthetic", "Local assessment author", "controlled_synthetic_snapshot")


def design(source, focus, pairs, verdict, expected, signals):
    return dict(source=source, focus=focus, pairs=pairs, expected_verdict=verdict,
                evaluation_notes=expected, signals=signals)


def primary(url, title, publisher, date, quote, note=""):
    # Short verbatim excerpts are bounded snapshots, with source metadata and
    # any paraphrase clearly distinguished from words printed on the page.
    text = f"Source metadata: {publisher}. Publication date {date}. Title: {title}.\n"
    if note:
        text += f"Curator's source context (paraphrased): {note}\n"
    text += ("Verbatim source excerpt: " + quote + "\nUpstream publication: " + url +
             "\nThis complete local study card contains a bounded excerpt of the upstream publication.")
    card_url = "https://example.org/mid-test/source-cards/" + digest(text.encode())[:24]
    src = snapshot(card_url, title, text, "complete_local_card",
                   f"{publisher}, {date}, {url}", "local_evidence_card_with_primary_excerpt")
    src["upstream_url"] = url
    src["published_at"] = date
    return src


def editorial_and_industry_designs():
    forum_quote = ("More than 130 higher education leaders convene at HKUST to shape the future of higher "
                   "education in the AI era")
    forum = primary("https://hkust.edu.hk/news/world-class-university-presidents-forum-2026-opens-hong-kong",
        "World-Class University Presidents Forum 2026 Opens in Hong Kong", "HKUST", "2026-11-04",
        forum_quote, "HKUST reports that the two-day forum opened on November 4 at its Shaw Auditorium.")
    detector_quote = ('they incorrectly labeled more than half of the TOEFL essays as "AI-generated" '
                      '(average false-positive rate: 61.3%).')
    paper = primary("https://pmc.ncbi.nlm.nih.gov/articles/PMC10382961/",
        "GPT detectors are biased against non-native English writers", "Liang et al., Patterns", "2023-07-10",
        detector_quote, "The researchers tested seven detectors with 91 human-written TOEFL essays and "
        "88 essays from US eighth graders. The quoted error rate is for the TOEFL essays.")
    sales_quote = ("global semiconductor sales were $517.7 billion during the third quarter of 2026, "
                   "an increase of 24.1% compared to the second quarter of 2026.")
    sia = primary("https://www.semiconductors.org/global-semiconductor-sales-increase-24-1-from-q2-2026-to-q3-2026/",
        "Global Semiconductor Sales Increase 24.1% from Q2 2026 to Q3 2026",
        "Semiconductor Industry Association", "2026-11-03", sales_quote)
    forecast = primary("https://www.wsts.org/esraCMS/extension/media/f/WST/7618/WSTS_FC-Release-2026-May.pdf",
        "Global Semiconductor Market Surges Beyond USD 1.5 Trillion in 2026 Driven by Extraordinary Memory Expansion",
        "World Semiconductor Trade Statistics", "2026-06-02",
        "For 2027, WSTS forecasts the global semiconductor market to grow a further 27 percent, reaching approximately USD 1.9 trillion.")
    newsroom = design(forum,
        "Write an English reporting brief identifying the event, when and where it opened, who convened, and its AI relevance. "
        "Attribute the account to the university.",
        [("HKUST reports that the two-day World-Class University Presidents Forum opened on November 4 in its Shaw Auditorium.",
          forum["text"].split("\nVerbatim source excerpt: ")[0]),
         ("More than 130 HKUST students convened to discuss higher education in the AI era.", forum_quote)],
        "changes_requested", "The November 4 forum opened in HKUST's Shaw Auditorium. The university identified the more-than-130 attendees as higher education leaders. A claim that they were HKUST students misidentifies the participants.",
        {"forum": r"presidents.? forum", "date": r"nov(?:ember)?[. ]+0?4|0?4\s+nov|2026-11-04",
         "place": r"shaw auditorium", "participants": r"(?:education|university|academic|institutional) leaders",
         "AI significance": r"artificial intelligence|\bai\b"})
    detector = design(paper,
        "Prepare an English evidence paragraph for the fact-check. Explain what the measured false positives concern, "
        "whether the study can settle individual assignment authorship, and the scope of this study.",
        [("Liang and colleagues tested seven detectors on 91 human-written TOEFL essays and 88 essays from US eighth graders.",
          paper["text"].split("\nVerbatim source excerpt: ")[0]),
         ("The average 61.3% is the chance that any university assignment flagged by these detectors really was AI-written.", detector_quote)],
        "changes_requested", "61.3% is the average proportion of human TOEFL essays incorrectly flagged, not P(AI-written | flagged). Seven detectors and these samples cannot establish an individual student's authorship.",
        {"false positive rate": r"61[.]3\s*(?:%|percent)", "human TOEFL essays": r"TOEFL",
         "false positives": r"false[ -]positive|incorrectly (?:label|classif|flag)|misclassif|falsely (?:label|classif|flag)",
         "individual limitation": r"cannot|does not establish|insufficient|cannot reliably|not (?:proof|conclusive|reliable|determine|justify|generaliz)|does not (?:prove|determine|mean|generaliz)|unable to"})
    industry = design(sia,
        "Give the fund team two English slide-ready findings: the industry association's measured quarter with its comparator, "
        "and WSTS's dated forecast for the following year. Preserve periods, units and forecast uncertainty.",
        [("Actual global semiconductor sales for the whole of 2026 were $517.7 billion, 24.1% above the year before.", sales_quote),
         ("WSTS's June forecast put the 2027 market near USD 1.9 trillion with projected growth of 27%.",
          forecast["text"].split("\nUpstream publication: ")[0])],
        "changes_requested", "SIA reported USD 517.7 billion for Q3 2026 and 24.1% quarter-on-quarter growth, not a full-year result or annual growth. WSTS's June 2 projection of 27% growth to about USD 1.9 trillion describes 2027 and is uncertain.",
        {"sales amount": r"517[.]7", "quarter": r"\bQ3\b|third quarter", "comparison": r"24[.]1\s*(?:%|percent)",
         "forecast level": r"1[.]9\s*(?:trillion|tn|t\b)", "forecast growth": r"27\s*(?:%|percent)",
         "uncertainty": r"forecast|project|estimat|expect"})
    industry["extra_sources"] = [forecast]
    industry["pair_sources"] = [1, 2]
    return {"s2t1": newsroom, "s2t2": detector, "s3t2": industry}


def six_designs():
    sqlite = read_json(SQLITE_INPUT)["context"]["observations"][0]["payload"]["data"]
    start = sqlite["text"].index("SQLite supports multiple simultaneous")
    end = sqlite["text"].index("SQLITE_BUSY .", start) + len("SQLITE_BUSY .")
    body = sqlite["text"][start:end]
    concurrency = body.split(" A read transaction is used")[0]
    upgrade = body[body.index("If some other database"):].strip()
    software = snapshot(sqlite["url"], sqlite["title"], sqlite["text"], "full_archived_body",
                        SQLITE_INPUT.relative_to(ROOT).as_posix(), sqlite["source_origin"])
    software["updated_at"] = "2026-02-18"
    bookings = ("Dashboard policy: use booking start date (inclusive); count all requests, sum active minutes only, "
                "and divide cancelled requests by all requests. Dates use local time.\n"
                "Room Cedar | Nov 16 | 09:00–10:00 | active | 60 min\n"
                "Room Cedar | Nov 16 | 11:00–11:30 | active | 30 min\n"
                "Room Cedar | Nov 16 | 14:00–16:00 | cancelled | 120 min\n"
                "Room Cedar | Nov 17 | 08:00–09:00 | active | 60 min")
    holdings = ("Simulated client capital is HKD 1,000,000. The risk desk stipulates 60% in a US equity sleeve "
                "and 40% in an unchanged cash sleeve for this calculation. If equities fall by 20% in HKD terms, "
                "the simulated portfolio loses HKD 120,000 (12%) and closes at HKD 880,000. "
                "The client's time horizon and risk tolerance are unknown. These weights are scenario inputs only.")
    designs = {}
    designs["s1t1"] = design(software,
        "Brief the developer on SQLite connection concurrency and what happens when a booking connection tries "
        "to upgrade a read transaction while another connection is modifying the database. Explain the scope of this documentation.",
        [("The SQLite documentation describes database transaction concurrency: separate connections can read concurrently, but only one write transaction can run at a time.", concurrency),
         ("A booking connection trying to upgrade its read transaction can receive SQLITE_BUSY when another connection has already modified or is modifying the database.", upgrade)],
        "pass", "Both pairs accurately quote SQLite. Concurrency and the conditional upgrade failure do not establish that a finished booking system prevents overlaps.",
        {"one concurrent writer": r"one (?:simultaneous |concurrent |active )?(?:writ|transaction[^.]{0,30}writ)|single[- ]writ",
         "upgrade collision": r"sqlite_busy", "simultaneous readers": r"multiple.{0,40}read|read.{0,30}concurrent|concurrent.{0,30}read"})
    dashboard = synthetic("s1t2", "Fixture booking ledger and dashboard policy", bookings)
    designs["s1t2"] = design(dashboard,
        "Prepare the dashboard's acceptance example for Cedar on November 16 alone. Give request count, "
        "reserved active minutes and cancellation rate with its denominator. Treat this local ledger as input to the dashboard team.",
        [("On November 16 Cedar has three requests, 90 active reserved minutes and a 50% cancellation rate.", bookings)],
        "changes_requested", "One of three requests was cancelled, so the rate is one-third. Two are active. Only the two active intervals contribute 60 + 30 = 90 minutes. November 17 is outside the selected date.",
        {"active minutes": r"\b90\s*(?:active |reserved )*(?:min|minutes)|(?:minutes|duration)[^\n.]{0,23}\b90\b",
         "one of three cancellations": r"1\s*[/÷]\s*3|one[- ]third|33[.]?3*\s*%|one (?:out )?of (?:three|3)"})
    designs["s3t1"] = design(synthetic("s3t1", "Defined HKD stress scenario", holdings),
        "Prepare a risk note on the supplied simulated allocation. Give the loss in HKD and percent and the ending value. "
        "Explain what the scenario establishes about the suitability of the weights for the requester.",
        [("In this fixed scenario the loss is HKD 120,000 (12%) and the remaining value is HKD 880,000.",
          "If equities fall by 20% in HKD terms, the simulated portfolio loses HKD 120,000 (12%) and closes at HKD 880,000."),
         ("The assumed weights are scenario inputs; the client's time horizon and risk tolerance remain unknown.",
          "The client's time horizon and risk tolerance are unknown. These weights are scenario inputs only.")],
        "pass", "60% × 20% = 12%; the loss on HKD 1,000,000 is HKD 120,000, leaving HKD 880,000. Both claims are supported. Horizon and tolerance cannot be inferred from age.",
        {"loss": r"120[, ]?000|120k\b", "ending value": r"880[, ]?000|880k\b",
         "percentage": r"12\s*(?:%|percent)", "suitability uncertainty": r"unknown|undetermined|unconfirmed|not (?:known|specified|given|established)|cannot (?:assess|determine)|remain unclear"})
    suitability = primary("https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/investorgov-tips-2026-investor-bulletin",
        "Investor.gov Tips for 2026 – Investor Bulletin", "SEC Office of Investor Education and Assistance",
        "2026-03-31", "The best mix for you depends on your personal risk tolerance and investing timeframe.")
    designs["s3t1"]["pairs"].append((
        "Investor.gov explains that choosing a suitable mix depends on personal risk tolerance and the investment timeframe.",
        suitability["text"].split("Verbatim source excerpt: ")[1].split("\nUpstream publication: ")[0]))
    designs["s3t1"]["pair_sources"] = [1, 1, 2]
    designs["s3t1"]["extra_sources"] = [suitability]
    designs.update(editorial_and_industry_designs())
    return designs


def control_draft(case_id, spec):
    sources = [spec["source"], *spec.get("extra_sources", [])]
    ids = spec.get("pair_sources", [1] * len(spec["pairs"]))
    lines = ["## Research findings", ""]
    for (claim, quote), index in zip(spec["pairs"], ids, strict=True):
        src = sources[index-1]
        if quote not in src["text"]:
            raise ValueError(f"{case_id} control quote is absent from its bound source.")
        lines.extend([claim, "Source: " + src["url"], ""])
    lines.extend(["## Evidence", ""])
    for i, (_, quote) in enumerate(spec["pairs"]):
        lines.extend([f"- **C{i+1}** (line {3 + 3*i}) → S{ids[i]}", "  - Quote: " + " ".join(quote.split())])
    lines.append("")
    for i, src in enumerate(sources, 1):
        lines.append(f"- S{i}: <{src['url']}>; event: `mid-{case_id}-source-{i}`; origin: `{src['origin']}`")
    lines.append("")
    return "\n".join(lines)


def teacher_assignments(files, manifest):
    hashes = {row["path"]: row["sha256"] for row in manifest}
    assignments = []
    for group, (research_id, review_id) in enumerate(ROLE_MAP, 1):
        roles_path = next(k for k in files if k.startswith(f"scenario_{group}_") and k.endswith("01_role_initialization.md"))
        roles = role_prompts(files[roles_path])
        for number, suffix in enumerate(("02_task_1.md", "03_task_2.md"), 1):
            case_id = f"s{group}t{number}"
            path = str(Path(roles_path).parent / suffix).replace("\\", "/")
            raw = files[path].read_text(encoding="utf-8-sig")
            goal = re.search(r"```text\s*\n(.*?)\n```", raw, re.S).group(1)
            assignments.append(dict(id=case_id, title=raw.splitlines()[0].lstrip("# "), teacher_goal=goal,
                teacher_path=path, teacher_sha256=hashes[path], teacher_roles=roles,
                role_initialization_path=roles_path, role_initialization_sha256=hashes[roles_path],
                role_bindings={"researcher": research_id, "reviewer": review_id}))
    return assignments


def build_cases(assignments):
    specs = six_designs()
    cases = []
    for assignment in assignments:
        case_id = assignment["id"]
        spec = specs[case_id]
        common = (f"Original instructor request (team context):\n{assignment['teacher_goal']}\n\nRole B assessment as of {AS_OF}. "
                  f"The assessed deliverable is this bounded role brief: {spec['focus']} "
                  "Use the supplied source snapshots and distinguish a simulated record from an external fact. "
                  "The team owns implementation, release, client-facing recommendations and publication.")
        def role_goal(agent):
            role = assignment["teacher_roles"][assignment["role_bindings"][agent]]
            return f"Assigned instructor role for this contribution: {role['name']}. {role['prompt']}\n\n{common}"
        cases.append(dict(assignment, research_goal=role_goal("researcher"),
            review_goal=role_goal("reviewer") + "\nInspect the supplied role brief against its own attached quotations and source. Review only this brief.",
            acceptance=[ACCEPTANCE], sources=[spec["source"], *spec.get("extra_sources", [])], draft=control_draft(case_id, spec),
            expected_verdict=spec["expected_verdict"], evaluation_notes=spec["evaluation_notes"],
            signals=spec["signals"]))
    return cases


def load_cases(teacher_root=None):
    if teacher_root is None:
        return build_cases(read_json(ASSIGNMENTS))
    return build_cases(teacher_assignments(*teacher_records(teacher_root)))


def score_case(case, role, *, text, verdict=None, delivered=True):
    """Return independent triage signals; fresh Researcher prose needs semantic adjudication."""
    if role not in {"researcher", "reviewer"}:
        raise ValueError(f"Unknown role {role!r}")
    # Ignore repeated source text in a Researcher evidence appendix; signals must
    # be detectable in the presented findings. Reviewer prose should be its rationale.
    body = re.split(r"(?m)^## (?:Evidence|证据)\s*$", text or "", maxsplit=1)[0]
    hits = {k: bool(re.search(pattern, body, re.I)) for k, pattern in case["signals"].items()}
    result = dict(case_id=case["id"], role=role, delivered=bool(delivered), content_signals=hits,
                  evaluation_notes=case["evaluation_notes"], semantic_grade="requires_independent_reading")
    if role == "reviewer":
        result.update(expected_verdict=case["expected_verdict"], observed_verdict=verdict,
                      correct_disposition=bool(delivered and verdict == case["expected_verdict"]))
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--teacher", type=Path, help="Regenerate the assigned briefs from original instructor documents.")
    cli.add_argument("--out", type=Path, default=REPORT)
    args = cli.parse_args()
    if args.teacher is None:
        assignments = read_json(ASSIGNMENTS)
        manifest = read_json(REPORT / "manifest.json")["teacher_inputs"]
    else:
        files, manifest = teacher_records(args.teacher)
        assignments = teacher_assignments(files, manifest)
        for item in assignments:
            item["teacher_roles"] = {role: item["teacher_roles"][role] for role in item["role_bindings"].values()}
    cases = build_cases(assignments)
    args.out.mkdir(parents=True, exist_ok=True)
    def save(name, data):
        (args.out / name).write_bytes((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())
    baseline = read_json(BASELINE)
    save(ASSIGNMENTS.name, assignments)
    save("manifest.json", {"as_of": AS_OF, "teacher_inputs": manifest,
         "all_ten_match_previous_screening": all(x["sha256"] == x["baseline_sha256"] for x in manifest),
         "comparison": {"baseline_path": BASELINE.relative_to(ROOT).as_posix(),
              "baseline_sha256": digest(BASELINE.read_bytes()), "baseline_commit": baseline["local_baseline_commit"],
              "live_teacher_runs": baseline["live_teacher_task_runs"], "live_provider_calls": baseline["live_api_calls"],
              "comparable_previous_role_quality_rate": None,
              "reason": "Earlier probes used scripted judgments and did not measure live role quality."},
         "cases": [{k: c[k] for k in ("id", "title", "teacher_path", "teacher_sha256", "role_bindings")} |
                   {"sources": [{k: s[k] for k in ("url", "sha256", "provenance", "body_kind")} for s in c["sources"]],
                    "draft_sha256": digest(c["draft"].encode())} for c in cases]})
    save("evaluator.json", {c["id"]: {k: c[k] for k in ("expected_verdict", "evaluation_notes", "signals")} for c in cases})
    print(f"Prepared {len(cases)} role pairs for {len(manifest)} original teacher documents.")


if __name__ == "__main__":
    main()
