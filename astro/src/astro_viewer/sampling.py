"""Evidence-based sampling warnings; never infer a distribution from a band or label."""

from functools import lru_cache
import hashlib
import json
from pathlib import Path

WARNING = "错误的抽样分布结果"
MANIFEST_WARNINGS = {}
ROOT_WARNINGS = {}
SKIP = {
    "groups",
    "groups_data",
    "raw",
    "truth",
    "file_sha256",
    "hashes",
    "checkpoints",
    "checkpoint",
    "training",
    "fullfield",
    "fullfield_provenance",
    "previews",
}
PATH_KEYS = {
    "manifest",
    "parent_manifest",
    "input_manifest",
    "mock_manifest",
    "source_manifest",
    "data_root",
    "source_root",
    "evaluation",
    "evaluation_root",
    "source_evaluation",
    "reused_completed_evaluation",
    "step",
    "input",
    "study",
    "pilot",
    "inference",
}


@lru_cache(maxsize=4096)
def read_metadata(path, mtime):
    value = json.loads(Path(path).read_text())
    return {k: v for k, v in value.items() if k not in SKIP} if isinstance(value, dict) else {}


def sampling_warnings(source):
    visited = set()
    evidence = {}

    def file(path, depth):
        if depth > 8 or str(path) in visited or not path.is_file():
            return
        visited.add(str(path))
        try:
            doc = read_metadata(str(path), path.stat().st_mtime_ns)
            walk(doc, depth, str(path))
            if doc.get("magnitude_policy", {}).get("distribution") == "uniform":
                key = hashlib.sha256(path.read_bytes()).hexdigest()
                MANIFEST_WARNINGS[key] = list(evidence.values())
                if doc.get("source_root"):
                    ROOT_WARNINGS[doc["source_root"]] = list(evidence.values())
        except (OSError, ValueError):
            return

    def walk(doc, depth=0, origin=None):
        if depth > 8:
            return
        if isinstance(doc, list):
            for item in doc:
                if isinstance(item, dict):
                    walk(item, depth + 1, origin)
            return
        if not isinstance(doc, dict):
            return
        policy = doc.get("magnitude_policy")
        if isinstance(policy, dict) and policy.get("distribution"):
            if policy["distribution"] == "uniform":
                evidence[origin or "inline"] = dict(
                    code="incorrect_uniform_magnitude_sampling",
                    label=WARNING,
                    policy=policy,
                    evidence=origin,
                    detail="历史 mock 使用 uniform 星等抽样，偏离 power(3) 后截取星等区间的约定。",
                )
            # A versioned manifest's explicit policy supersedes its ancestor.
            return
        for key in ("manifest_sha256", "parent_manifest_sha256"):
            for warning in MANIFEST_WARNINGS.get(doc.get(key), []):
                evidence[warning["evidence"] or "inline"] = warning
        for key in ("data_root", "source_root"):
            for warning in ROOT_WARNINGS.get(doc.get(key), []):
                evidence[warning["evidence"] or "inline"] = warning
        for key, value in doc.items():
            if key in SKIP:
                continue
            if isinstance(value, (dict, list)):
                walk(value, depth + 1, origin)
            elif key in PATH_KEYS and isinstance(value, str) and value.startswith("/"):
                path = Path(value)
                if path.suffix == ".json":
                    file(path, depth + 1)
                elif path.is_dir():
                    for candidate in [
                        path / "manifest.json",
                        path / "summary.json",
                        path / "metadata.json",
                        path / "status.json",
                        path / "study.json",
                        path.parent / "metadata.json",
                        path.parent / "status.json",
                        path.parent / "input/manifest.json",
                    ]:
                        file(candidate, depth + 1)

    walk(source)
    return list(evidence.values())


def annotate_entry(entry, catalog):
    source = {}
    if entry.get("provenance"):
        path = catalog.locate(entry["provenance"])
        source = read_metadata(str(path), path.stat().st_mtime_ns)
    elif entry.get("kind") == "comparison" and catalog.roots.get("legacy"):
        # Old static comparison pages kept their provenance in comparison.json.
        from astro_viewer.catalog import contained

        relative = entry.get("legacy_url", "").removeprefix("/scaling/")
        if relative and not relative.startswith("/"):
            path = contained(catalog.roots["legacy"], Path(relative).parent / "comparison.json")
            if path.is_file():
                source = read_metadata(str(path), path.stat().st_mtime_ns)
    warnings = sampling_warnings(source)
    return {**entry, "sampling_warnings": warnings}
