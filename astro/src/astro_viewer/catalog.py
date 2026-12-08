"""A layout adapter writes references, never copies scientific artifacts."""

import hashlib
import json
from pathlib import Path
from urllib.parse import unquote


def read_json(path):
    return json.loads(Path(path).read_text())


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def file_hash(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def contained(root, relative):
    root = Path(root).resolve()
    path = (root / unquote(str(relative))).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Resource escapes its registered root")
    return path


class Catalog:
    """Resource identity is content + interpretation; location is replaceable."""

    def __init__(self, document):
        self.document = document
        self.resources = document.setdefault("resources", {})
        self.roots = document.setdefault("roots", {})

    def locate(self, resource_id):
        resource = self.resources[resource_id]
        return contained(self.roots[resource["root"]], resource["relative"])

    def add(self, root, relative, *, sha256=None, **interpretation):
        path = contained(self.roots[root], relative)
        if not path.is_file():
            raise FileNotFoundError(path)
        sha256 = sha256 or file_hash(path)
        identity = {"sha256": sha256, **interpretation}
        resource_id = digest(identity)
        self.resources.setdefault(
            resource_id,
            {
                **identity,
                "root": root,
                "relative": str(path.relative_to(self.roots[root])),
                "bytes": path.stat().st_size,
            },
        )
        return resource_id


class LegacyScalingAdapter:
    """Import validated legacy exports, including their frozen statistics."""

    def __init__(self, catalog):
        self.catalog = catalog
        self.site = Path(catalog.roots["legacy"])

    def url_path(self, url):
        if not url.startswith("/scaling/"):
            raise ValueError(f"Unsupported legacy URL: {url}")
        return contained(self.site, url.removeprefix("/scaling/"))

    def register(self, base, descriptor):
        path = contained(self.site, (base / descriptor["path"]).relative_to(self.site))
        interpretation = {key: descriptor[key] for key in ("dtype", "shape") if key in descriptor}
        return self.catalog.add(
            "legacy",
            path.relative_to(self.site),
            sha256=descriptor.get("sha256"),
            **interpretation,
        )

    def import_all(self):
        entries = read_json(self.site / "experiments/catalog.json")["experiments"]
        experiments = []
        for entry in entries:
            variants = entry.get("variants") or [{}]
            for variant in variants:
                spec = {**entry, **variant}
                identifier = entry["id"] + ("::" + variant["id"] if variant.get("id") else "")
                record = {
                    "id": identifier,
                    "experiment_id": entry["id"],
                    "title": entry["title"],
                    "tag": variant.get("label", ""),
                    "date": entry.get("date", "unknown"),
                    "family": entry.get("family", ""),
                    "kind": entry["kind"],
                    "legacy_url": spec.get("frame")
                    or spec.get("curves")
                    or spec.get("base", "/scaling/"),
                }
                if spec.get("manifest") and entry["kind"] == "scaling":
                    self.import_manifest(record, spec)
                experiments.append(record)
        self.catalog.document["experiments"] = experiments
        return experiments

    def import_manifest(self, record, spec):
        manifest_path = self.url_path(spec["manifest"])
        base = self.url_path(spec["base"])
        manifest = read_json(manifest_path)
        # A preview's 10 groups are NEVER an evaluation sample count or dataset identity.
        record.update(
            {
                key: manifest.get(key)
                for key in (
                    "ks",
                    "groups",
                    "models",
                    "model_labels",
                    "image_shape_yx",
                    "bands",
                    "policy_label",
                    "coordinates",
                    "aperture_depths",
                    "aperture_depth_reference_model",
                    "model_policies",
                    "default_k",
                    "group_bands",
                )
            }
        )
        record["manifest"] = self.catalog.add("legacy", manifest_path.relative_to(self.site))
        record["statistics"] = {}
        statistics = manifest.get("statistics") or {"all": manifest}
        for band, descriptors in statistics.items():
            record["statistics"][band] = {
                key: self.register(base, descriptors[key])
                for key in ("summary", "curves", "forced_boxplots")
                if descriptors.get(key)
            }
        record["groups_data"] = {}
        for group, descriptors in manifest.get("resources", {}).items():
            item = {"panels": {}}
            if descriptors.get("truth"):
                item["truth"] = self.register(base, descriptors["truth"])
                truth = read_json(self.catalog.locate(item["truth"]))
                if truth.get("image"):
                    item["truth_image"] = self.register(base, truth["image"])
            for key, descriptor in descriptors.get("panels", {}).items():
                panel_id = self.register(base, descriptor)
                panel = read_json(self.catalog.locate(panel_id))
                item["panels"][key] = {
                    "metadata": panel_id,
                    "k": panel.get("k"),
                    "model": panel.get("model"),
                    **{
                        name: self.register(base, panel[name])
                        for name in ("image", "segmentation")
                        if panel.get(name)
                    },
                }
            record["groups_data"][group] = item
        if manifest.get("provenance"):
            record["provenance"] = self.register(base, manifest["provenance"])
            provenance = read_json(self.catalog.locate(record["provenance"]))
            record["dataset"] = {
                "id": provenance.get("pack_sha256") or "unverified:" + record["experiment_id"],
                "pack": provenance.get("pack"),
                "identity_verified": bool(provenance.get("pack_sha256")),
                "note": (
                    "Dataset matching requires a verified pack revision; "
                    "preview groups are not a fingerprint."
                ),
            }
            record["provenance_summary"] = compact(provenance)
        else:
            record["dataset"] = {
                "id": "unverified:" + record["experiment_id"],
                "identity_verified": False,
            }
        record["fullfield"] = []
        fullfield = base / "fullfield"
        if fullfield.is_dir():
            for path in sorted(fullfield.glob("*.fits")):
                if path.name.startswith("._"):
                    continue
                resource_id = self.catalog.add("legacy", path.relative_to(self.site), format="fits")
                record["fullfield"].append({"name": path.stem, "resource": resource_id})
            for name in ("manifest.json", "all168_manifest.json"):
                if (fullfield / name).is_file():
                    record.setdefault("fullfield_provenance", {})[name] = compact(
                        read_json(fullfield / name)
                    )


def compact(value, depth=0):
    """Retain policies/hashes/paths, omit per-file prediction lists and large sample tables."""
    if depth > 10:
        return "[nested record; see original provenance]"
    if isinstance(value, dict):
        return {
            key: compact(item, depth + 1)
            for key, item in value.items()
            if key not in {"predictions", "samples", "group_records", "per_group", "files"}
        }
    if isinstance(value, list):
        if len(value) > 40:
            return {
                "count": len(value),
                "preview": [compact(item, depth + 1) for item in value[:3]],
            }
        return [compact(item, depth + 1) for item in value]
    return value
