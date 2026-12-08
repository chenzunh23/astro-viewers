"""Discover audited paired simulations under the registered managed-run root."""

import json
from pathlib import Path
import threading
import time

from .catalog import contained, digest, file_hash, read_json


class PairedSources:
    # Search contracts only, never images or checkpoints recursively. These are the
    # maintained standalone and training-hook layouts, independent of run/model names.
    PATTERNS = (
        "*/*/*/*/artifacts/contract.json",
        "*/*/*/*/artifacts/*/contract.json",
        "*/*/*/*/artifacts/validation_response/*/contract.json",
        "*/*/*/*/artifacts/validation_response/*/*/contract.json",
    )

    def __init__(self, state):
        self.state = Path(state)
        self.lock = threading.RLock()
        self.contracts = {}
        self.cache = {}
        self.next_scan = 0

    def candidates(self, runs):
        if time.monotonic() >= self.next_scan:
            paths = {p for pattern in self.PATTERNS for p in runs.glob(pattern)}
            for p in paths:
                stat = p.stat()
                stamp = (stat.st_size, stat.st_mtime_ns)
                if p not in self.contracts or self.contracts[p][0] != stamp:
                    try:
                        spec = read_json(p)
                    except json.JSONDecodeError:
                        # A syncing contract is not a completed scientific dataset.
                        self.contracts.pop(p, None)
                        continue
                    if not isinstance(spec, dict) or not all(
                        key in spec for key in ("magnitudes", "groups", "sources_per_group")
                    ):
                        continue
                    self.contracts[p] = (stamp, spec)
            self.contracts = {p: v for p, v in self.contracts.items() if p in paths}
            self.next_scan = time.monotonic() + 15
        return self.contracts.items()

    @staticmethod
    def matches(info, checkpoint, kind):
        sha = info.get("sha256", info.get("checkpoint_sha256"))
        if info.get("weight_step", info.get("step")) != checkpoint.get("step") or not sha:
            return False
        return (
            sha == checkpoint.get("weights")
            or kind == "jwst"
            and info.get("original_checkpoint", info.get("checkpoint")) == checkpoint.get("path")
        )

    def readers(self, registry, checkpoints, band):
        runs = registry.catalog.roots.get("runs")
        if not runs or not checkpoints:
            return []
        with self.lock:
            with registry.lock:
                targets = registry.store.all("checkpoints")
                numbers = list(
                    registry.store.db.execute("SELECT model_id,model_no FROM model_records")
                )
            output = []
            for contract, (_, spec) in self.candidates(Path(runs)):
                root = contract.parent
                kind = (
                    "jwst"
                    if spec.get("band") in ("F115W", "F444W")
                    and isinstance(spec.get("models"), list)
                    else "hsc"
                )
                source_band = spec.get("band", "HSC-I")
                if band != "all" and source_band != band:
                    continue
                infos = spec.get("models", spec.get("manifest", {}).get("checkpoints", []))
                related_infos = list(infos.values()) if isinstance(infos, dict) else list(infos)
                baseline = spec.get("manifest", {}).get("baseline")
                if baseline:
                    related_infos.append(baseline)
                if isinstance(infos, dict):
                    infos = [
                        info
                        for arm, info in infos.items()
                        if arm not in ("base48k", "base48000", "coadd")
                    ]
                else:
                    infos = [
                        info
                        for info in infos
                        if info.get("arm") not in ("parent", "base48000", "coadd")
                    ]
                matches = [
                    c
                    for c in checkpoints.values()
                    if c.get("verified") and any(self.matches(i, c, kind) for i in infos)
                ]
                if not matches:
                    continue
                if kind == "hsc":
                    for receipt in root.glob("worker*/*/complete.json"):
                        info = read_json(receipt).get("checkpoint")
                        if info:
                            related_infos.append(info)
                # New checkpoints in other runs must not invalidate already audited
                # tables. Include this simulation's controls so late registrations
                # still appear, with their exact checkpoint identity and model number.
                related_targets = [
                    c
                    for c in targets
                    if c.get("verified") and any(self.matches(i, c, kind) for i in related_infos)
                ]
                related_models = {c["model_id"] for c in related_targets}
                registry_key = digest(
                    [
                        related_targets,
                        [tuple(n) for n in numbers if n[0] in related_models],
                    ]
                )
                reader = self.load(root, kind, matches, registry_key)
                if reader:
                    output.append(reader)
            return output

    def load(self, root, kind, checkpoints, registry_key):
        status_path = root / "status.json"
        files = None
        if status_path.is_file():
            status = read_json(status_path)
            if status.get("status") != "succeeded":
                return None
            if status.get("weights_sha256") and not any(
                c["step"] == status.get("microstep")
                and c["weights"] == status["weights_sha256"]
                and c["model_id"] == status.get("model_id")
                for c in checkpoints
            ):
                # A baseline can also be selected from this simulation. The exporter
                # verifies its own receipt; the status attests the primary model.
                if not any(c["weights"] == status["weights_sha256"] for c in self._targets()):
                    raise ValueError("Paired response status attests no registered checkpoint")
            files = status.get("files")
            primary = next(
                (
                    c
                    for c in self._targets()
                    if c.get("weights") == status.get("weights_sha256")
                    and c.get("model_id") == status.get("model_id")
                    and c.get("step") == status.get("microstep")
                ),
                None,
            )
            if status.get("weights_sha256") and (
                not primary
                or Path(status.get("checkpoint", "")).resolve() != Path(primary["path"]).resolve()
            ):
                raise ValueError("Paired response checkpoint path/identity mismatch")
        marker = root / ("complete.json" if kind == "jwst" else "review.json")
        if not marker.is_file():
            return None
        if read_json(marker).get("status") != ("succeeded" if kind == "jwst" else "passed"):
            return None
        payloads = [root / "contract.json", marker]
        if (root / "forced.parquet").is_file():
            payloads.extend([root / "forced.parquet", root / "complete.json"])
        else:
            tables = sorted(root.glob("worker*/*/forced.parquet"))
            if len(tables) < 3:
                return None
            payloads.extend(tables)
            payloads.extend(p.parent / "complete.json" for p in tables)
        payloads = sorted(set(payloads))
        if not all(p.is_file() for p in payloads):
            return None
        signature = [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in payloads]
        key = digest(
            [
                "paired-discovery-v2-operators",
                str(root),
                registry_key,
                signature,
                file_hash(status_path) if status_path.is_file() else None,
            ]
        )
        if key in self.cache:
            return self.cache[key]
        if files is not None:
            for p in payloads:
                name = str(p.relative_to(root))
                receipt = files.get(name)
                if (
                    not receipt
                    or p.stat().st_size != receipt["size"]
                    or file_hash(contained(root, name)) != receipt["sha256"]
                ):
                    raise ValueError(f"Paired payload SHA256 mismatch: {name}")
        from .paired_export import Exporter, write
        from .paired_photometry import PairedPhotometry

        for c in checkpoints:
            if kind == "hsc" and file_hash(c["path"]) != c["weights"]:
                raise ValueError("Selected checkpoint file SHA256 mismatch")

        output = self.state / "paired-photometry" / key
        exporter = Exporter(output, self.state)
        getattr(exporter, kind)(root)
        document = dict(
            schema="astro-viewer.paired-photometry.v1", cohorts=list(exporter.cohorts.values())
        )
        selected = {c["id"] for c in checkpoints}
        if not any(
            selected.intersection(s["checkpoint_ids"])
            for c in document["cohorts"]
            for s in c["series"]
        ):
            raise ValueError("Paired response has no exact verified selected checkpoint")
        write(output / "paired_photometry.json", document)
        reader = PairedPhotometry(output / "paired_photometry.json")
        self.cache[key] = reader
        return reader

    def _targets(self):
        import sqlite3

        with sqlite3.connect(f"file:{self.state / 'registry.sqlite'}?mode=ro", uri=True) as db:
            return [json.loads(r[0]) for r in db.execute("SELECT document FROM checkpoints")]
