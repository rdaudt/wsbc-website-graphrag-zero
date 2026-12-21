"""Immutable release inventories and the single active-release pointer."""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .run_manifest import atomic_json, check_id, contained, encoded, file_info, writer_lock


@dataclass(frozen=True)
class SearchRelease:
    database: Path
    vectors: Path
    release_id: str | None = None
    build_run_id: str | None = None

    def provenance(self):
        return {"release_id": self.release_id, "build_run_id": self.build_run_id,
                "lineage_status": "recorded" if self.release_id else "legacy"}


def release_metadata(directory, build_run_id, database_digest, configuration):
    artifacts = [{"path": file.relative_to(directory).as_posix(), **file_info(file)}
                 for file in sorted(directory.rglob("*")) if file.is_file()]
    metadata = {"schema_version": 1, "build_run_id": build_run_id, "database_digest": database_digest,
                "configuration": configuration, "artifacts": artifacts}
    return metadata | {"release_id": hashlib.sha256(encoded(metadata)).hexdigest()}


def read_release(root, release_id, verify=False):
    directory = contained(root / "releases", check_id(release_id, 64))
    metadata = json.loads(contained(directory, "snapshot.json").read_bytes())
    payload = {key: value for key, value in metadata.items() if key != "release_id"}
    if (metadata.get("schema_version") != 1 or metadata.get("release_id") != release_id
            or hashlib.sha256(encoded(payload)).hexdigest() != release_id):
        raise ValueError("Release metadata fingerprint or version mismatch")
    check_id(metadata["build_run_id"])
    if verify:
        actual = {file.relative_to(directory).as_posix() for file in directory.rglob("*") if file.is_file()}
        expected = {item["path"] for item in metadata["artifacts"]} | {"snapshot.json"}
        if actual != expected:
            raise ValueError("Release artifact inventory mismatch")
        for item in metadata["artifacts"]:
            if file_info(contained(directory, item["path"])) != {k: item[k] for k in ("sha256", "bytes")}:
                raise ValueError(f"Release artifact changed: {item['path']}")
    return SearchRelease(directory / "lexical.sqlite", directory / "dense", release_id,
                         metadata["build_run_id"])


def pointer(root):
    file = root / "active.json"
    if not file.exists():
        return None
    value = json.loads(file.read_bytes())
    check_id(value["release_id"], 64)
    return value


def active_release(root, legacy_database, legacy_vectors):
    current = pointer(root)
    if current is None:
        return SearchRelease(legacy_database, legacy_vectors)
    return read_release(root, current["release_id"])


def publish(root, release_id, recorder, expected_pointer, action="publish"):
    root.mkdir(parents=True, exist_ok=True)
    with writer_lock(root / ".publication.lock"):
        previous = pointer(root)
        if previous != expected_pointer:
            raise ValueError("Active release changed since this operation began")
        read_release(root, release_id, verify=True)
        event = {"release_id": release_id, "previous_release_id": previous["release_id"] if previous else None,
                 "publication_event_id": uuid4().hex, "publication_run_id": recorder.id, "action": action}
        recorder.event("publication", "intent", event)
        atomic_json(root / "active.json", event)
        recorder.summary["publication"] = event
        recorder.event("publication", "committed", event)
        return event
