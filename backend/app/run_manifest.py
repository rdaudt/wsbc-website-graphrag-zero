"""Local run journal, artifact inventory, and integrity verification."""

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.metadata import distributions
from pathlib import Path
from uuid import uuid4


def now():
    return datetime.now(UTC).isoformat()


def encoded(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def atomic_json(path, data):
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(encoded(data) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def file_info(path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
            size += len(block)
    return {"bytes": size, "sha256": digest.hexdigest()}


def contained(root, relative):
    root = root.resolve()
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Invalid relative artifact path")
    path = root
    for part in relative.parts:
        path /= part
        if path.is_symlink():
            raise ValueError("Symlink in artifact path")
    if not path.resolve().is_relative_to(root):
        raise ValueError("Artifact outside root")
    return path


def check_id(value, size=32):
    if not isinstance(value, str) or len(value) != size or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("Invalid identifier")
    return value


@contextmanager
def writer_lock(path):
    with path.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def environment():
    root = Path(__file__).resolve().parents[2]

    def git(*args):
        result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True, timeout=10)
        return result.stdout

    try:
        revision = git("rev-parse", "HEAD").decode().strip()
        diff = git("diff", "--binary", "HEAD")
        dirty = bool(git("status", "--porcelain", "--untracked-files=all"))
        untracked = git("ls-files", "--others", "--exclude-standard", "-z", "--", "backend", "pyproject.toml")
        files = {}
        for path in filter(None, os.fsdecode(untracked).split("\0")):
            files[path] = file_info(contained(root, path))
    except (OSError, subprocess.SubprocessError, ValueError):
        revision, dirty, diff, files = None, None, b"", {}
    return {
        "git_commit": revision, "git_dirty": dirty,
        "tracked_diff_sha256": hashlib.sha256(diff).hexdigest() if diff else None,
        "untracked_execution_files": files,
        "exact_code_replay": bool(revision and dirty is False),
        "python": sys.version.split()[0], "os": platform.system(),
        "os_release": platform.release(), "architecture": platform.machine(),
        "packages": dict(sorted((d.metadata["Name"], d.version)
                                for d in distributions() if d.metadata.get("Name"))),
    }


class RunRecorder:
    def __init__(self, root, kind, settings=None, parents=()):
        self.id = uuid4().hex
        self.root = root.resolve()
        self.path = self.root / self.id
        self.summary = {
            "schema_version": 1, "run_id": self.id, "kind": kind, "status": "running",
            "started_at": now(), "finished_at": None, "settings": settings or {},
            "parents": list(parents), "environment": environment(), "artifacts": [],
        }
        self.summary["parent_manifests"] = {
            parent: file_info(contained(self.root / check_id(parent), "manifest.json")) for parent in parents
        }
        self.sequence = 0

    def __enter__(self):
        self.path.mkdir(parents=True, exist_ok=False)
        self.lock = writer_lock(self.path / ".writer.lock")
        self.lock.__enter__()
        try:
            self.event("run", "started", {"manifest": self.summary})
        except BaseException:
            self.lock.__exit__(*sys.exc_info())
            raise
        return self

    def __exit__(self, kind, error, traceback):
        try:
            status = "interrupted" if isinstance(error, KeyboardInterrupt) else "failed" if error else "succeeded"
            self.summary.update(status=status, finished_at=now())
            self.event("run", status, {"error_code": kind.__name__} if kind else {})
            self.register_file("journal", self.path / "events.jsonl")
        finally:
            self.lock.__exit__(kind, error, traceback)

    def event(self, stage, state, details=None):
        self.sequence += 1
        event = {"sequence": self.sequence, "at": now(), "stage": stage,
                 "state": state, "details": details or {}}
        with (self.path / "events.jsonl").open("ab") as stream:
            stream.write(encoded(event) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        self.summary["last_sequence"] = self.sequence
        atomic_json(self.path / "manifest.json", self.summary)

    @contextmanager
    def stage(self, name):
        start = time.monotonic()
        details = {}
        self.event(name, "started")
        try:
            yield details
        except BaseException as error:
            self.event(name, "interrupted" if isinstance(error, KeyboardInterrupt) else "failed",
                       {"error_code": type(error).__name__, "elapsed_ms": round((time.monotonic() - start)*1000)})
            raise
        else:
            self.event(name, "succeeded", details | {"elapsed_ms": round((time.monotonic() - start)*1000)})

    def register_file(self, role, path, *, checkpoint=True):
        relative = path.absolute().relative_to(self.path).as_posix()
        item = {"role": role, "path": relative, **file_info(contained(self.path, relative))}
        self.summary["artifacts"].append(item)
        if checkpoint:
            atomic_json(self.path / "manifest.json", self.summary)
        return item

    def freeze(self, role, source, relative):
        destination = contained(self.path, relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
        return self.register_file(role, destination)


def load_manifest(root, run_id):
    path = contained(root, check_id(run_id))
    manifest = json.loads(contained(path, "manifest.json").read_bytes())
    if manifest.get("schema_version") != 1 or manifest.get("run_id") != run_id:
        raise ValueError("Unsupported manifest or mismatched run ID")
    return path, manifest


def read_events(path, allow_torn=False):
    raw = contained(path, "events.jsonl").read_bytes()
    if not raw.endswith(b"\n"):
        if not allow_torn or b"\n" not in raw:
            raise ValueError("Incomplete journal record")
        raw = raw[:raw.rfind(b"\n") + 1]
    events = [json.loads(line) for line in raw.splitlines()]
    if [e["sequence"] for e in events] != list(range(1, len(events) + 1)):
        raise ValueError("Journal sequence is discontinuous")
    return events


def verify_run(root, run_id, ancestors=()):
    if run_id in ancestors:
        raise ValueError("Run lineage contains a cycle")
    path, manifest = load_manifest(root, run_id)
    events = read_events(path)
    if (manifest["last_sequence"] != len(events) or events[-1]["stage"] != "run"
            or events[-1]["state"] != manifest["status"] or manifest["status"] == "running"):
        raise ValueError("Run summary and terminal journal record disagree")
    inventory = manifest["artifacts"]
    if not any(item["role"] == "journal" and item["path"] == "events.jsonl" for item in inventory):
        raise ValueError("Journal is absent from artifact inventory")
    for item in inventory:
        if file_info(contained(path, item["path"])) != {key: item[key] for key in ("bytes", "sha256")}:
            raise ValueError(f"Artifact changed: {item['path']}")
    for parent in manifest["parents"]:
        parent_path, _ = load_manifest(root, parent)
        expected = manifest["parent_manifests"].get(parent)
        if not expected or file_info(contained(parent_path, "manifest.json")) != expected:
            raise ValueError("Parent manifest changed")
        verify_run(root, parent, (*ancestors, run_id))
    return manifest

def recover_run(root, run_id, active=None):
    path, manifest = load_manifest(root, run_id)
    with writer_lock(path / ".writer.lock"):
        path, manifest = load_manifest(root, run_id)
        journal = contained(path, "events.jsonl")
        raw = journal.read_bytes()
        events = read_events(path, allow_torn=True)
        if manifest["last_sequence"] > len(events):
            raise ValueError("Journal is shorter than the committed summary")
        if any(item["role"] == "journal" for item in manifest["artifacts"]):
            raise ValueError("Run already finalized")
        if not raw.endswith(b"\n"):
            tail = raw[raw.rfind(b"\n") + 1:]
            (path / "torn-event.bin").write_bytes(tail)
            with journal.open("r+b") as stream:
                stream.truncate(len(raw) - len(tail))
                stream.flush()
                os.fsync(stream.fileno())
        recorder = RunRecorder.__new__(RunRecorder)
        recorder.id, recorder.path, recorder.summary = run_id, path, manifest
        recorder.sequence = len(events)
        if (path / "torn-event.bin").exists():
            recorder.register_file("interrupted_journal_tail", path / "torn-event.bin", checkpoint=False)
        intent = next((e["details"] for e in reversed(events)
                       if e["stage"] == "publication" and e["state"] == "intent"), None)
        if intent and active == intent and not any(
            e["stage"] == "publication" and e["state"] == "committed" for e in events
        ):
            recorder.summary["publication"] = intent
            recorder.event("publication", "reconciled", intent)
        last = events[-1]
        terminal = last["state"] if last["stage"] == "run" and last["state"] in {
            "succeeded", "failed", "interrupted"
        } else "interrupted"
        recorder.summary.update(status=terminal, finished_at=now())
        recorder.event("run", terminal, {"recovered": True})
        recorder.register_file("journal", journal)
        return recorder.summary
