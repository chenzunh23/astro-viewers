"""Read frozen paired simulations without changing standard mock-test identities."""

import copy
import json
from pathlib import Path

from .catalog import contained, file_hash, read_json


class PairedPhotometry:
    def __init__(self, manifest=None, state=None):
        self.root = Path(manifest).resolve().parent if manifest else Path(state)
        self.document = (
            read_json(manifest)
            if manifest
            else dict(schema="astro-viewer.paired-photometry.v1", cohorts=[])
        )
        if self.document.get("schema") != "astro-viewer.paired-photometry.v1":
            raise ValueError("Expected paired-photometry.v1")
        self.cache = {}
        from .paired_discovery import PairedSources

        self.live = PairedSources(state) if state else None

    def series(self, spec):
        path = contained(self.root, spec["file"])
        stat = path.stat()
        key = (str(path), spec["sha256"], stat.st_size, stat.st_mtime_ns)
        if key not in self.cache:
            if file_hash(path) != spec["sha256"]:
                raise ValueError("Paired photometry asset SHA256 mismatch")
            value = read_json(path)
            if value["id"] != spec["id"]:
                raise ValueError("Paired photometry series identity mismatch")
            self.cache[key] = value
        return copy.deepcopy(self.cache[key])

    def project(self, entry, registry, k, band):
        """Resolve exact checkpoints, never a nearest step or an ordinary GT=0 bin."""
        if registry is None:
            return {"cohorts": []}
        with registry.lock:
            mapping = entry.get("arm_result_ids", {})
            rows = {a: registry.store.get("results", rid) for a, rid in mapping.items()}
            if not rows:
                # Legacy cards still carry an exact entry/series origin in the registry.
                for row in registry.store.db.execute("SELECT result_id,document FROM origins"):
                    origin = json.loads(row["document"])
                    if origin.get("entry") == entry["id"]:
                        r = registry.store.get("results", row["result_id"])
                        if r["k"] == k:
                            rows[r["source_arm"]] = r
            checkpoints = {
                r["checkpoint_id"]: registry.store.get("checkpoints", r["checkpoint_id"])
                for r in rows.values()
                if r.get("checkpoint_id")
            }
        readers = [self]
        if self.live and k == 8:
            # Already published identities retain their frozen cohorts. In particular,
            # selecting the common parent must not adopt every historical pilot that
            # happened to include it as a control.
            covered = {
                cid
                for c in self.document["cohorts"]
                for s in c["series"]
                for cid in s["checkpoint_ids"]
                if cid in checkpoints
                and s["registry_weights"][cid] == checkpoints[cid]["weights"]
                and any(
                    r.get("checkpoint_id") == cid and c["band"] in r["band"] for r in rows.values()
                )
            }
            readers.extend(
                self.live.readers(
                    registry, {cid: c for cid, c in checkpoints.items() if cid not in covered}, band
                )
            )
        cohorts = {}
        owners = {}
        specs = {}
        for reader in readers:
            for cohort in reader.document["cohorts"]:
                current = cohorts.setdefault(cohort["id"], {**cohort, "series": []})
                for spec in cohort["series"]:
                    key = (cohort["id"], spec["id"])
                    if key in owners:
                        old = owners[key].series(specs[key])
                        new = reader.series(spec)
                        if old["rows"] != new["rows"] or old.get("blank") != new.get("blank"):
                            raise ValueError(
                                "Conflicting paired measurements for the same scientific identity"
                            )
                        continue
                    owners[key] = reader
                    specs[key] = spec
                    current["series"].append(spec)
                # Specs keep their original root; merging never rewrites a frozen manifest.
        output = []
        for cohort in cohorts.values():
            if cohort["k"] != k or (band != "all" and cohort["band"] != band):
                continue
            matched = {}
            for spec in cohort["series"]:
                if spec["role"] == "coadd":
                    continue
                arms = [
                    a
                    for a, r in rows.items()
                    if r.get("checkpoint_id") in spec["checkpoint_ids"]
                    and cohort["band"] in r["band"]
                    and r["k"] == k
                    and checkpoints[r["checkpoint_id"]]["weights"]
                    == spec["registry_weights"][r["checkpoint_id"]]
                ]
                if arms:
                    matched[spec["id"]] = arms
            if not matched:
                continue
            items = []
            for spec in cohort["series"]:
                if spec["id"] not in matched and spec["role"] not in ("coadd", "baseline"):
                    continue
                item = owners[(cohort["id"], spec["id"])].series(spec)
                item["matched_arms"] = matched.get(spec["id"], [])
                item["reference_control"] = spec["id"] not in matched
                items.append(item)
            output.append(
                {
                    **{key: v for key, v in cohort.items() if key != "series"},
                    "series": items,
                    "has_selected_model": any(
                        spec["role"] == "model" and spec["id"] in matched
                        for spec in cohort["series"]
                    ),
                }
            )
        # Prefer the cohort of selected models over unrelated baseline-only simulations.
        if any(c["has_selected_model"] for c in output):
            output = [c for c in output if c["has_selected_model"]]
        matched_arms = {a for c in output for s in c["series"] for a in s["matched_arms"]}
        unavailable = [
            {"arm": a, "label": entry.get("models", {}).get(a, a)}
            for a, r in rows.items()
            if r["model_id"] != "coadd" and a not in matched_arms
        ]
        return {"cohorts": output, "unavailable": unavailable}
