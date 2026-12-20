"""User-facing names for immutable files; work orders keep their original paths."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import os

from evo_ma.artifacts.store import FileArtifactStore


def public_name(name, ref):
    path = PurePosixPath(name)
    source = sha256(ref["artifact_id"].encode()).hexdigest()[:8]
    label = f"v{ref['version']}-{ref['sha256'][:8]}-{source}"
    # Leave room for the tag in a single filesystem component.
    stem = path.stem.encode()[:180].decode(errors="ignore")
    return {"download_name": f"{stem}.{label}{path.suffix}", "version_label":label,
            "target_selector":f"{ref['artifact_id']}@{ref['version']}"}


def describe(documents, snapshot, scope):
    from .customer_products import current_submissions
    current = current_submissions(snapshot, scope)
    retained = (snapshot.get("revision_workflow") or {}).get("retained_documents", [])
    result = []
    for doc in documents:
        ref = doc["ref"]
        identity = public_name(doc["name"], ref)
        item = {**doc, **identity}
        if (doc.get("file_review") or {}).get("ref") == ref:
            item["file_review"] = {**doc["file_review"], **identity}
        manifest = snapshot["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
        submitted = current.get((manifest.get("owner_agent"), doc["name"]), [])
        if submitted:
            if ref not in submitted:
                item["submission_state"] = "historical_or_unsubmitted"
            else:
                item["submission_state"] = "current_submission" if len(submitted) == 1 else "competing_submission"
        elif any(d.get("ref") == ref and d.get("name") == doc["name"] for d in retained):
            item["submission_state"] = "retained_prior_version"
        elif manifest.get("artifact_io") == "revision_input":
            item["submission_state"] = "prior_input"
        else:
            author = snapshot.get("tasks", {}).get(manifest.get("source_task_id"), {})
            if (author.get("status") == "DONE" and author.get("input", {}).get("scope_id") == scope
                    and ref in author.get("artifact_refs", [])):
                item["submission_state"] = "author_submitted"
            elif manifest.get("artifact_io") == "gateway":
                item["submission_state"] = "exported_draft"
            else:
                item["submission_state"] = "unverified_origin"
        result.append(item)
    return result


def _safe_name(name):
    relative = FileArtifactStore._relative(name)
    if not relative.parts or PureWindowsPath(name).drive or ":" in name:
        raise ValueError("Download requires a relative file path.")
    return name


def _save(directory, filename, data):
    _safe_name(filename)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / filename
    temp = NamedTemporaryFile(dir=directory, delete=False)
    staging = Path(temp.name)
    try:
        with temp:
            temp.write(data)
        try:
            os.link(staging, target)  # Publish atomically without overwriting a prior download.
        except FileExistsError:
            if target.is_symlink() or not target.is_file() or target.read_bytes() != data:
                raise ValueError("A different file already exists at the download destination.")
    finally:
        staging.unlink()
    return str(target)


def _archive(files):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, text in sorted(files.items()):
            # Fixed headers keep a repeated download byte-for-byte identical.
            info = ZipInfo(_safe_name(name))
            archive.writestr(info, text.encode("utf-8"), compress_type=ZIP_DEFLATED)
    return stream.getvalue()


def download_file(directory, packet):
    ref, files = packet["ref"], packet["files"]
    if len(files) == 1:
        name, text = next(iter(files.items()))
        filename = public_name(_safe_name(name), ref)["download_name"]
        return _save(directory, filename, text.encode("utf-8"))
    if not files:
        raise ValueError("This artifact contains no downloadable files.")
    return _save(directory, public_name("bundle.zip", ref)["download_name"], _archive(files))


def download_delivery(sessions, session_id, delivery_id, directory):
    run = next((r for r in sessions.export(session_id)["runs"]
                if r.get("delivery_review", {}).get("delivery_id") == delivery_id), None)
    if not run or not run["delivery_review"]["documents"]:
        raise ValueError("Choose a file delivery by its exact delivery ID.")
    review = run["delivery_review"]
    files = {}
    names = set()
    for doc in review["documents"]:
        ref = doc["ref"]
        packet = sessions.artifact(session_id, ref["artifact_id"], ref["version"])
        if packet["ref"] != ref:
            raise ValueError("The downloaded version differs from the delivery receipt.")
        for name, text in packet["files"].items():
            if name.casefold() in names:
                raise ValueError("Multiple files share a path in this package; download their exact versions individually.")
            names.add(name.casefold())
            files[name] = text
    destination = _save(directory, f"delivery-{delivery_id}.zip", _archive(files))
    return {"delivery_id":delivery_id, "status":review["status"], "documents":review["documents"], "saved_to":destination}
