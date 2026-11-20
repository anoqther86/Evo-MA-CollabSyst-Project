"""Read-only ledger preservation evidence; never copies contents or credentials.

Run before and after the campaign. The output contains only relative filenames,
byte lengths and SHA-256 values. This script never edits or resets any ledger.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys


BASE = Path("/home/aurora/evocollab-sandbox")
EXCLUDED = "role-b-research-recovery-v42-control"


def snapshot():
    files = []
    for directory in sorted(BASE.glob("role-b-*-control")):
        if directory.name == EXCLUDED or directory.is_symlink() or not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.json")):
            if path.is_file() and not path.is_symlink():
                raw = path.read_bytes()
                files.append({"path": str(path.relative_to(BASE)), "bytes": len(raw),
                              "sha256": hashlib.sha256(raw).hexdigest()})
    if not files:
        raise RuntimeError("No prior ledger files found; cannot claim preservation.")
    return {"schema_version": 1, "observed_at_utc": datetime.now(timezone.utc).isoformat(),
            "new_campaign_excluded": EXCLUDED, "files": files}


def main():
    result = snapshot()
    if len(sys.argv) == 2:
        before = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
        result["matches_before"] = before["files"] == result["files"]
        if not result["matches_before"]:
            print(json.dumps(result, indent=2))
            raise SystemExit("Prior ledger hash set changed.")
    elif len(sys.argv) > 2:
        raise SystemExit("Usage: snapshot_prior_ledgers.py [prior-snapshot.json]")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
