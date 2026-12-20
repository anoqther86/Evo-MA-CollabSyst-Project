"""Verify the ordinary user's route from changing inputs to observable application results."""
from pathlib import PurePosixPath
import re

APP = re.compile(r"\b(?:app(?:lication)?|dashboard|interactive (?:interface|tool|chart|map)|web tool|"
                 r"command.line (?:tool|program)|data processor|converter|analy[sz]er|utility|script|pipeline)\b",re.I)
STATIC_TASK = re.compile(r"\b(?:write|prepare|deliver|draft|compose|make|create)\b[^.!?\n]{0,40}"
                         r"\b(?:guide|handbook|manual|article|presentation|slides|static report)\b",re.I)
BUILD_APP = re.compile(r"\b(?:build|extend|implement|develop|create|deliver)\b[^.!?\n]{0,38}"
                       r"\b(?:dashboard|application|app|interactive (?:tool|map|chart)|converter|utility)\b",re.I)
DATA = re.compile(r"\b(?:records?|data(?:set)?s?|logs?|transactions?|csv|json|spreadsheets?|input files?|readings)\b",re.I)
SOURCE = re.compile(r"\b(?:import|upload|ingest|load|connect to|read from|use|using|process|open)\b.{0,100}?"
                    r"\b(?:real|actual|existing|live|external|uploaded|provided|supplied|selected|user|system.s|our|their|my|from)\b",re.I)
DIRECT_INPUT = re.compile(r"\b(?:import|upload|ingest|read from|connect to)\b[^.!?\n]{0,75}?"
                          r"\b(?:records?|data(?:set)?s?|csv|json|spreadsheets?|files?|database|store|logs?)\b",re.I)
DEMO_ONLY = re.compile(r"\b(?:use|show|with|from)\s+(?:only\s+)?(?:illustrative|example|mock|synthetic|sample|demo)\s+(?:records|data|bookings|inputs)\s*(?:only\b|(?:[.;]|$))|"
                       r"\b(?:illustrative|example|mock|synthetic|sample)\s+(?:data|dataset|records)\s+only\b",re.I)
EXEC_SUFFIX = {".py",".html",".htm",".js",".mjs",".ts",".tsx",".jsx",".go",".java",".sh"}
INGRESS = re.compile(r"(?:\bfetch\s*\(|\bXMLHttpRequest|\bFileReader|\.files\s*\[|\.files\b|\bdataTransfer|"
                     r"showOpenFilePicker|indexedDB|localStorage\s*\.\s*getItem|WebSocket\s*\(|"
                     r"\.read_text\s*\(|\.read_bytes\s*\(|open\s*\(|\.connect\s*\(|read_csv\s*\(|"
                     r"readFile(?:Sync)?\s*\(|sys\.stdin|\.getReader\s*\(|os\.ReadFile\s*\()",re.I)
SOURCE_EDIT = re.compile(r"\b(?:replace|edit|modify|change)\b.{0,75}?\b(?:array|source code|source file|hardcoded|constant)\b",re.I)
GUIDANCE = ("The requester needs a working route from ordinary external input to the delivered product's result. "
    "Provide a normal-user import, upload, file, stream, service or store connection, and show how to use it. "
    "A demo dataset can accompany the product. Replacing a constant in its source is not a user input route. "
    "Compare two distinct inputs and corresponding observable outputs on the same submitted version. "
    "Declare any browser interaction that was not run. A browser upload can be a valid delivered interface; "
    "there is no requirement for a CLI. Keep supporting tests internal unless requested.")


def required(goal, updates=()):
    instructions = [goal,*updates]
    scope = "\n".join(instructions)
    if not APP.search(scope) or (STATIC_TASK.search(scope) and not BUILD_APP.search(scope)):
        return False
    for text in reversed(instructions):
        if DEMO_ONLY.search(text):
            return False
        if DATA.search(text) and (SOURCE.search(text) or DIRECT_INPUT.search(text)):
            return True
    return False


def product(name):
    return PurePosixPath(name).suffix.lower() in EXEC_SUFFIX


def assess(name, sources, trial, receipts):
    """Return a blocking correction or a visible qualification of review coverage."""
    body = sources[name]
    candidate = trial if isinstance(trial,dict) else {}
    route = candidate.get("entry_excerpt","")
    file = candidate.get("entry_file",name)
    cases = candidate.get("cases",[])
    linked = file == name or (isinstance(file,str) and re.search(r"(?<![\w.-])"+re.escape(file)+r"(?![\w.-])",body))
    demonstrated = linked and file in sources and isinstance(route,str) and route.strip() and route in sources[file]
    has_entry = demonstrated and (INGRESS.search(route) or not SOURCE_EDIT.search(route))
    guidance = ("Expose and document an ordinary user input path to the delivered product. "
                "Exercise the same release with two different external inputs and check the resulting display or output.")
    if SOURCE_EDIT.search(body) and not (demonstrated and INGRESS.search(sources[file])):
        return "The supplied implementation directs the user to edit source code to replace its example data. " + guidance, ""
    if not has_entry:
        return "No exact implementation passage identifies a working user data interface. " + guidance, ""
    if (not isinstance(cases,list) or len(cases)!=2 or
        any(not isinstance(row,dict) or not all(isinstance(row.get(k),str) and row[k].strip()
            for k in ("input","result")) for row in cases) or
        any(cases[0][k].strip()==cases[1][k].strip() for k in ("input","result"))):
        return "Give two distinct input examples and the distinct, observable results that would demonstrate the actual connection.", ""
    if candidate.get("mode") == "executed":
        for row in cases:
            receipt = receipts.get(row.get("request_id")) if isinstance(row.get("request_id"),str) else None
            if (not receipt or not isinstance(receipt.get("output"),str) or
                    not any(row["input"] in line and row["result"] in line for line in receipt["output"].splitlines())):
                return "The claimed input and output pair lacks a matching successful execution receipt on this version.", ""
        return "", ""
    if candidate.get("mode") != "inspected" or not INGRESS.search(route):
        return "Static evidence does not identify where the program actually obtains external input. " + guidance, ""
    return "", ("Input path inspected in " + file + ". The two input/output examples are expected results. "
                "End-to-end operation on external records remains unverified.")
