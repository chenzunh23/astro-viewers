"""One detection result with explicitly selectable, immutable photometry policies."""

import copy

from .store import identity

POLICY_LABELS = {
    "linear_after": "线性 r5 · 总测光",
    "linear_paired": "线性 r5 · 注入前后差分",
    "pipeline_after": "Background2D + annulus · 总测光",
    "pipeline_paired": "Background2D + annulus · 注入前后差分",
}


def group_policies(registry, ids):
    store = registry.store
    groups = {}
    for rid in dict.fromkeys(ids):
        row = store.get("results", rid)
        branch = row.get("source", {}).get("photometry_branch")
        if branch not in POLICY_LABELS:
            raise ValueError("Expected an explicit supported photometry branch")
        key = tuple(
            row.get(f)
            for f in ("model_id", "checkpoint_id", "case_id", "inference_id", "k", "route")
        )
        members = groups.setdefault(key, {})
        if branch in members:
            raise ValueError("Duplicate photometry policy for the same inference")
        members[branch] = row
    planned = []
    for members in groups.values():
        if set(members) != set(POLICY_LABELS):
            raise ValueError("All four photometry policies are required")
        base = members["linear_after"]
        profiles = []
        for row in members.values():
            for field in ("curves", "depths", "groups", "truth_sources", "band", "shape"):
                if row[field] != base[field]:
                    raise ValueError(f"Photometry policies have different {field}")
            evaluation = copy.deepcopy(store.get("profiles", row["evaluation_id"]))
            evaluation.pop("id")
            for field in ("forced_photometry_operator", "forced_measurement"):
                evaluation["configuration"].pop(field, None)
            profiles.append(evaluation)
        if any(profile != profiles[0] for profile in profiles):
            raise ValueError("Detection evaluation profiles differ")
        profile = profiles[0]
        profile["id"] = identity("evaluation", profile)
        refs = {policy: row["id"] for policy, row in members.items()}
        doc = copy.deepcopy(base)
        doc.pop("superseded_by", None)
        doc.pop("supersession_reason", None)
        doc.update(
            id=identity("result", ["photometry-policies-v1", refs, profile["id"]]),
            evaluation_id=profile["id"],
            photometry_policy_results=refs,
            default_photometry_policy="linear_after",
        )
        for row in members.values():
            if row.get("superseded_by") not in (None, doc["id"]):
                raise ValueError("Photometry policy already superseded by another result")
        planned.append((profile, doc, members))
    # Validate all groups before changing any result or supersession pointer.
    for profile, doc, members in planned:
        store.put("profiles", profile)
        store.put("results", doc)
        for row in members.values():
            store.put(
                "results",
                dict(
                    row,
                    superseded_by=doc["id"],
                    supersession_reason="Same detections; selectable immutable photometry policies",
                ),
            )
    return [doc["id"] for _, doc, _ in planned]
