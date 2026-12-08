"""Registered training TIFF views and durable, reversible review annotations.

Dataset paths are resolved by a trusted catalog adapter. Review decisions never
mutate training indices or science files. Coordinate boxes are native xywh,
zero based; a frame index refers to the stored TIFF, not a shuffled training slot.
"""

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading

import numpy as np
import tifffile

from .catalog import contained, digest, file_hash, read_json


class ReviewConflict(ValueError):
    """An annotation was edited by another browser since it was read."""


class TrainingReview:
    def __init__(self, catalog, state):
        self.catalog = catalog
        self.path = Path(state) / "training-review.sqlite"
        self.lock = threading.RLock()
        self.datasets = {}
        for spec in catalog.document.get("training_datasets", []):
            index = contained(catalog.roots[spec["index"]["root"]], spec["index"]["relative"])
            revision = file_hash(index)
            if revision != spec["index_sha256"]:
                raise ValueError(f"Training index changed: {spec['id']}")
            payload = read_json(index)
            if payload.get("schema") != "jwst.raw_injection_index.v1":
                raise ValueError("Unsupported training index adapter")
            stacks = []
            for st in payload["stacks"]:
                relative = Path(st["path"]).relative_to(spec["source_root"])
                path = contained(catalog.roots[spec["asset_root"]], relative)
                stat = path.stat()
                stacks.append(
                    {
                        **st,
                        "relative": str(relative),
                        "size": stat.st_size,
                        "mtime_ns": stat.st_mtime_ns,
                    }
                )
            self.datasets[spec["id"]] = {
                "spec": spec,
                "revision": revision,
                "index_path": str(index),
                "stacks": stacks,
                "samples": payload["samples"],
            }
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS annotations (
                id TEXT PRIMARY KEY, dataset TEXT NOT NULL, version INTEGER NOT NULL,
                active INTEGER NOT NULL, document TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL,
                version INTEGER NOT NULL, document TEXT NOT NULL)""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                yield db
        finally:
            db.close()

    def overview(self):
        counts = Counter(
            a["dataset"] for a in self.annotations(active_only=True, current_only=True)
        )
        return {
            "datasets": [
                {
                    "id": key,
                    "label": d["spec"]["label"],
                    "revision": d["revision"],
                    "samples": len(d["samples"]),
                    "stacks": len(d["stacks"]),
                    "marked": counts[key],
                    "bands": sorted({s["band"] for s in d["stacks"]}),
                }
                for key, d in self.datasets.items()
            ]
        }

    def annotations(self, dataset=None, active_only=False, current_only=False):
        with self.connect() as db:
            rows = db.execute("SELECT document FROM annotations ORDER BY rowid DESC").fetchall()
        return [
            a
            for (raw,) in rows
            if (a := json.loads(raw))
            and (dataset is None or a["dataset"] == dataset)
            and (not active_only or a["active"])
            and (
                not current_only
                or self.datasets.get(a["dataset"], {}).get("revision") == a["dataset_revision"]
            )
        ]

    def _sample(self, dataset, sample):
        d = self.datasets[dataset]
        sample = int(sample)
        if not 0 <= sample < len(d["samples"]):
            raise ValueError("Sample index out of range")
        row = d["samples"][sample]
        st = d["stacks"][row["stack"]]
        return d, row, st

    @staticmethod
    def _matches(annotation, st, row):
        return annotation["asset_sha256"] == st["sha256"] and (
            annotation["scope"] == "frame"
            or annotation["bbox_xywh"] == [row["x"], row["y"], 128, 128]
        )

    def samples(self, dataset, band="", query="", status="all", offset=0, limit=80):
        d = self.datasets[dataset]
        if status not in ("all", "marked", "unmarked", "hints"):
            raise ValueError("Invalid review filter")
        offset, limit = int(offset), int(limit)
        if offset < 0 or not 1 <= limit <= 200:
            raise ValueError("Invalid page bounds")
        marks = self.annotations(dataset, active_only=True, current_only=True)
        by_asset = {}
        for a in marks:
            by_asset.setdefault(a["asset_sha256"], []).append(a)
        hints = d["spec"].get("review_hints", [])
        rows = []
        for index, row in enumerate(d["samples"]):
            st = d["stacks"][row["stack"]]
            if band and st["band"] != band:
                continue
            name = f"{st['name']}__y{row['y']}x{row['x']}"
            if query.lower() not in name.lower():
                continue
            marked = sum(self._matches(a, st, row) for a in by_asset.get(st["sha256"], []))
            hint = next(
                (
                    h["reason"]
                    for h in hints
                    if h["asset_sha256"] == st["sha256"]
                    and h["bbox_xywh"] == [row["x"], row["y"], 128, 128]
                ),
                None,
            )
            if (
                status == "marked"
                and not marked
                or status == "unmarked"
                and marked
                or status == "hints"
                and not hint
            ):
                continue
            rows.append(
                {
                    "sample": index,
                    "name": name,
                    "band": st["band"],
                    "x": row["x"],
                    "y": row["y"],
                    "frames": st["shape"][0],
                    "marked": marked,
                    "hint": hint,
                }
            )
        return {
            "dataset": dataset,
            "total": len(rows),
            "offset": offset,
            "rows": rows[offset : offset + limit],
        }

    def _resource(self, d, st, bbox, frame, operation="frame"):
        # TIFF content hashes come from the frozen training index, not a per-open
        # multi-GB hash. Keep interpretation and source version in tile identity.
        return self.catalog.add(
            d["spec"]["asset_root"],
            st["relative"],
            sha256=st["sha256"],
            format="training-tiff",
            source_shape=st["shape"],
            source_size=st["size"],
            source_mtime_ns=st["mtime_ns"],
            shape=[bbox[3], bbox[2]],
            bbox_xywh=bbox,
            frame=frame,
            operation=operation,
            unit="stored TIFF units (no new normalization)",
        )

    def view(self, dataset, sample, frame=0, full=False):
        with self.lock:
            d, row, st = self._sample(dataset, sample)
            frame = int(frame)
            if not 0 <= frame < st["shape"][0]:
                raise ValueError("Frame index out of range")
            x, y = row["x"], row["y"]
            bbox = [x, y, 128, 128]
            if x < 0 or y < 0 or x + 128 > st["shape"][2] or y + 128 > st["shape"][1]:
                raise ValueError("Training crop outside source")
            resources = {
                "frame": self._resource(d, st, bbox, frame),
                "coadd": self._resource(d, st, bbox, None, "finite_mean"),
            }
            cx, cy = max(0, x - 192), max(0, y - 192)
            context = [cx, cy, min(512, st["shape"][2] - cx), min(512, st["shape"][1] - cy)]
            resources["context"] = self._resource(d, st, context, frame)
            if full:
                resources["full"] = self._resource(
                    d, st, [0, 0, st["shape"][2], st["shape"][1]], frame
                )
            marks = [
                a for a in self.annotations(dataset, current_only=True) if self._matches(a, st, row)
            ]
            return {
                "dataset": dataset,
                "revision": d["revision"],
                "sample": int(sample),
                "stack": st["name"],
                "band": st["band"],
                "frame": frame,
                "frames": st["shape"][0],
                "bbox_xywh": bbox,
                "context_bbox_xywh": context,
                "source_shape": st["shape"],
                "asset_sha256": st["sha256"],
                "source_path": str(
                    contained(self.catalog.roots[d["spec"]["asset_root"]], st["relative"])
                ),
                "sigma_ref": st["sigma_ref"],
                "sigma_frame": st["sigma_frames"][frame],
                "resources": resources,
                "annotations": marks,
                "note": (
                    "Original TIFF values before centering, clipping or injection. "
                    "Reference is a finite-pixel mean of the complete stored time pool, "
                    "not a sampled training input."
                ),
            }

    def annotate(self, data):
        dataset, sample, scope = data["dataset"], int(data["sample"]), data["scope"]
        d, row, st = self._sample(dataset, sample)
        if data["revision"] != d["revision"]:
            raise ReviewConflict("Dataset revision changed; reload before marking")
        if scope not in ("crop_frame", "crop_all", "frame"):
            raise ValueError("Unknown annotation scope")
        frame = None if scope == "crop_all" else int(data["frame"])
        if frame is not None and not 0 <= frame < st["shape"][0]:
            raise ValueError("Frame index out of range")
        reason, note = data.get("reason", "unspecified"), data.get("note", "")
        if reason not in {
            "unspecified",
            "bright_structure",
            "stripe",
            "outlier",
            "coverage",
            "other",
        }:
            raise ValueError("Invalid review reason")
        if not isinstance(note, str) or len(note) > 2000 or type(data["active"]) is not bool:
            raise ValueError("Invalid annotation")
        bbox = None if scope == "frame" else [row["x"], row["y"], 128, 128]
        identity = {
            "dataset_revision": d["revision"],
            "asset_sha256": st["sha256"],
            "scope": scope,
            "bbox_xywh": bbox,
            "frame_index": frame,
        }
        identifier = digest(identity)
        now = datetime.now(timezone.utc).isoformat()
        with self.lock, self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute(
                "SELECT version, document FROM annotations WHERE id=?", (identifier,)
            ).fetchone()
            version = old[0] if old else 0
            if int(data["expected_version"]) != version:
                raise ReviewConflict("Annotation changed in another window; reload before saving")
            document = {
                "schema": "astro-viewer.training-annotation.v1",
                "id": identifier,
                **identity,
                "dataset": dataset,
                "sample": sample,
                "stack": st["name"],
                "band": st["band"],
                "source": {
                    "root": d["spec"]["asset_root"],
                    "relative": st["relative"],
                    "index": d["spec"]["index"],
                    "shape": st["shape"],
                    "hash_basis": (
                        "frozen training index; source bytes are not rehashed on every view"
                    ),
                },
                "active": data["active"],
                "reason": reason,
                "note": note,
                "decision": "flag_for_cleaning_review",
                "applied_to_training": False,
                "version": version + 1,
                "created_at": json.loads(old[1])["created_at"] if old else now,
                "updated_at": now,
            }
            raw = json.dumps(document, ensure_ascii=False, allow_nan=False)
            db.execute(
                "INSERT OR REPLACE INTO annotations VALUES (?,?,?,?,?)",
                (identifier, dataset, version + 1, int(data["active"]), raw),
            )
            db.execute(
                "INSERT INTO events(id,version,document) VALUES (?,?,?)",
                (identifier, version + 1, raw),
            )
        return document

    def export(self, dataset=None):
        if dataset is not None and dataset not in self.datasets:
            raise KeyError(dataset)
        with self.connect() as db:
            rows = db.execute("SELECT sequence,document FROM events ORDER BY sequence").fetchall()
        return {
            "schema": "astro-viewer.training-review-export.v1",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "applied_to_training": False,
            "coordinates": "native zero-based xywh; frame_index is the stored TIFF time index",
            "datasets": [
                {"id": key, **d["spec"]}
                for key, d in self.datasets.items()
                if dataset is None or key == dataset
            ],
            "annotations": self.annotations(dataset),
            "history": [
                {"sequence": seq, **a}
                for seq, raw in rows
                if (a := json.loads(raw)) and (dataset is None or a["dataset"] == dataset)
            ],
        }


def read_training_image(path, resource, operation):
    """Slice mapped TIFFs; coadds accumulate one crop at a time, never a full cube."""
    stat = path.stat()
    if stat.st_size != resource["source_size"] or stat.st_mtime_ns != resource["source_mtime_ns"]:
        raise ValueError("Training asset changed after registration; reload its dataset revision")
    array = tifffile.memmap(path, mode="r")
    if list(array.shape) != resource["source_shape"]:
        raise ValueError("TIFF shape disagrees with training index")
    x, y, width, height = resource["bbox_xywh"]

    def read(slices):
        sy, sx = slices
        selection = (
            slice(y + sy.start, y + sy.stop, sy.step),
            slice(x + sx.start, x + sx.stop, sx.step),
        )
        if resource["operation"] == "frame":
            return array[(resource["frame"],) + selection]
        if resource["operation"] != "finite_mean" or width * height > 128 * 128:
            raise ValueError("Unsupported training reference view")
        total = count = None
        for frame in range(array.shape[0]):
            values = array[(frame,) + selection]
            valid = np.isfinite(values)
            if total is None:
                total = np.zeros(values.shape, dtype=np.float64)
                count = np.zeros(values.shape, dtype=np.int32)
            total += np.where(valid, values, 0)
            count += valid
        return np.divide(total, count, out=np.full_like(total, np.nan), where=count > 0)

    return operation(read, (height, width), {"BUNIT": resource["unit"]})
