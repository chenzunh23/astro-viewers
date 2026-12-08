"""Read-only SwanLab links/status for explicitly registered training runs."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import threading

from .workspace import timestamp

URL = re.compile(r"https://swanlab\.cn/@[\w.-]+/[\w.-]+/runs/[\w-]+")


def run_path(root, run_id):
    if not re.fullmatch(r"20\d\d-\d\d-\d\d_\d{6}_[\w.-]+", run_id):
        return None
    return Path(root) / run_id[:4] / run_id[:7] / run_id[:10] / run_id


def discover(root, run_id):
    path = run_path(root, run_id)
    if path is None or not (path / "log.txt").is_file():
        return None
    with (path / "log.txt").open("rb") as f:
        head = f.read(65536).decode(errors="replace")
    urls = URL.findall(head)
    if not urls:
        return None
    return {"run_id": run_id, "url": urls[-1], "state": "UNKNOWN", "source": "SwanLab"}


def refresh_links(registry, fetch=None):
    root = registry.catalog.roots.get("runs", "/data/zc/run")
    with registry.lock:
        registrations = registry.registrations()
        old = registry.store.meta("training_links", {})
    links = {}
    for reg in registrations:
        for rid in reg["run_ids"]:
            item = discover(root, rid)
            if item:
                previous = next((r for r in old.get(reg["model_id"], []) if r["run_id"] == rid), {})
                links.setdefault(reg["model_id"], []).append({**item, **previous})
    # Publish links immediately; remote availability never blocks the viewer.
    with registry.lock, registry.store.db:
        registry.store.set_meta("training_links", links)
        registry.store.bump()

    def query(item):
        try:
            if fetch is None:
                import swanlab

                path = item["url"].split("/@", 1)[1].replace("/runs/", "/")
                data = swanlab.Api().run(path).json()
            else:
                data = fetch(item["url"])
            # SDK releases have returned both a plain run and a data envelope.
            data = data.get("data", data)
            state = data.get("state")
            if state not in {"RUNNING", "FINISHED", "CRASHED", "ABORTED", "OFFLINE"}:
                raise ValueError("Unknown SwanLab state")
            item.update(state=state, checked_at=timestamp(), sync_error=False)
        except Exception:
            # Never return SDK exception text (may contain credentials or headers).
            item.update(sync_error=True, attempted_at=timestamp())
        return item

    with ThreadPoolExecutor(max_workers=2) as pool:
        for _ in pool.map(query, [r for rows in links.values() for r in rows]):
            pass
    with registry.lock, registry.store.db:
        registry.store.set_meta("training_links", links)
        registry.store.bump()


def start_training_links(registry):
    def poll():
        while True:
            try:
                refresh_links(registry)
            except Exception:
                pass  # Keep the previous snapshot if local run metadata is unavailable.
            threading.Event().wait(300)

    threading.Thread(target=poll, daemon=True, name="viewer-training-links").start()
