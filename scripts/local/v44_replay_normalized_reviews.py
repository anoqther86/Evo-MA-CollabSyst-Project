"""Run the final output normalizer on the three actual recorded review sequences."""
from pathlib import Path

import v44_js_loop as js
import v44_js_resume as resume
import v44_python_comparison as py
import v44_loop_transport as transport

base = transport.base
OUT = py.OUT.parent / "verification" / "normalized-reviews"


def main():
    image_record = base.load_object(py.IMAGE_MANIFEST)
    image = Path(image_record["candidate_path"])
    if base.sha_file(image) != image_record["candidate_sha256"]:
        raise ValueError("Runtime image mismatch.")
    sources = transport.package_hashes()
    jobs = [(sample, py.OUT / "reinspection" / sample, py.OUT / "results" / sample / "public",
             py.history.WORKER) for sample in ("sample-b", "sample-a")]
    js_final = js.REPORT / "resume" / "results" / "review-final"
    jobs.append(("javascript-final", js_final, js_final / "public", js.WORKER))
    OUT.mkdir(parents=True, exist_ok=False)
    for name, recorded, public, worker in jobs:
        if transport.package_hashes() != sources:
            raise ValueError("Candidate package changed during offline replay.")
        packet = base.load_object(public / "input.json")
        client = resume.ReplayClient(recorded)
        target = OUT / name
        target.mkdir()
        result = transport.bridge(transport.worker_command(worker, public, image), packet, client, target)
        if client.calls != 2:
            raise ValueError("Expected the exact two recorded judgments.")
        original = base.load_object(recorded / "final.json")["reply"]["payload"]
        actual = result["worker_final"]["reply"]["payload"]
        if actual["reviewed_artifacts"] != original["reviewed_artifacts"] or actual["verdict"] != original["verdict"]:
            raise ValueError("The post-render correction changed the reviewed artifact or verdict.")
        base.save(target / "provenance.json", {"new_http_attempts": 0,
            "replay_verified": "Exact messages and schema for both requests; both responses reproduced.",
            "packet_sha256": base.sha_file(public / "input.json"),
            "original_final_sha256": base.sha_file(recorded / "final.json"),
            "original_input_kind": "recorded first reading, live second reading" if name != "javascript-final"
                                   else "two live readings of accepted version 2",
            "rendered_sha256": base.sha_file(target / "final.json"), "verdict": actual["verdict"]})
        print(name, actual["verdict"], flush=True)
    base.save(OUT / "manifest.json", {"source_files": sources, "new_http_attempts": 0,
        "topics": [name for name, *_ in jobs], "image_sha256": image_record["candidate_sha256"]})


if __name__ == "__main__":
    main()
