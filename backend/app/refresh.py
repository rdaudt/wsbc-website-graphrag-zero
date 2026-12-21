import shutil
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from .dense import LocalEmbeddings, build_dense
from .graph import build_graph
from .index import build


def refresh(records, destination, vectors, cache):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as staging:
        candidate = Path(staging) / "candidate.sqlite"
        counts = build(records, candidate)
        dense = build_dense(candidate, vectors, cache, LocalEmbeddings())
        graph = build_graph(candidate, vectors)
        if destination.exists():
            previous = sha256(destination.read_bytes()).hexdigest()
            history = destination.parent / "history"
            history.mkdir(exist_ok=True)
            checkpoint = history / (previous + ".sqlite")
            if not checkpoint.exists():
                temporary = Path(staging) / "previous.sqlite"
                shutil.copyfile(destination, temporary)
                temporary.replace(checkpoint)
        candidate.replace(destination)
    return {"counts": counts, "dense": dense, "graph": graph}


def rollback(destination, vectors, snapshot):
    if len(snapshot) != 64 or any(c not in "0123456789abcdef" for c in snapshot):
        raise ValueError("Invalid snapshot ID")
    history = destination.parent / "history"
    checkpoint = history / (snapshot + ".sqlite")
    if not checkpoint.is_file() or sha256(checkpoint.read_bytes()).hexdigest() != snapshot:
        raise ValueError("Snapshot is unavailable")
    if not (vectors / snapshot / "topics.json").is_file():
        raise ValueError("Retained snapshot is missing its graph")
    with TemporaryDirectory(dir=destination.parent) as staging:
        restored = Path(staging) / "restore.sqlite"
        shutil.copyfile(checkpoint, restored)
        restored.replace(destination)
    return {"snapshot": snapshot}
