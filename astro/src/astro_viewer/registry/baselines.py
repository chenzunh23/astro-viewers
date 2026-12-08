"""Identify baseline preprocessing without relabeling immutable historical science."""

from mock_test_pipeline.jwst.baseline import baseline_policy
from .identity import metadata


def policy_for(source, k):
    meta = metadata(source)
    explicit = meta.get("coadd_baseline") or meta.get("source_identity", {}).get("coadd_baseline")
    if explicit:
        if isinstance(explicit, str):
            return dict(policy=explicit, comparison_eligible=not explicit.startswith("raw "))
        return explicit
    if meta.get("model_family") == "official_asteris8":
        return baseline_policy(k)
    preprocessing = meta.get("preprocessing_policy") or meta.get("source_identity", {}).get(
        "preprocessing", {}
    ).get("policy")
    if preprocessing in {"raw_upper3_median_excess_v1", "raw_coadd_then_clip_v1"}:
        return {"policy": "raw_valid_mean", "comparison_eligible": False}
    return None


def eligible(result):
    if result.get("superseded_by"):
        return False
    if result.get("model_id") != "coadd":
        return True
    policy = policy_for(result.get("source", {}), result["k"])
    return not policy or policy.get("comparison_eligible", True)


def current_recommendations(chosen, available):
    """Follow immutable policy variants to their selectable grouped result."""
    by_id = {r["id"]: r for r in available}
    recommended = set()
    for row in chosen:
        for rid in row.get("recommended_baselines", []):
            seen = set()
            while by_id[rid].get("superseded_by"):
                if rid in seen:
                    raise ValueError("Cyclic baseline supersession")
                seen.add(rid)
                rid = by_id[rid]["superseded_by"]
            if eligible(by_id[rid]):
                recommended.add(rid)
    return recommended


def coadd_option_key(row):
    # An option represents a protocol, not one numerical export of that protocol.
    # Keep distinct inference/evaluation policies and populations separate.
    return (
        *(row.get(f) for f in ("case_id", "inference_id", "evaluation_id", "k", "route", "scope")),
        tuple(sorted(row.get("photometry_policy_results", {}))),
    )


def deduplicate_coadd_options(candidates, chosen, recommended):
    """Choose one export per Coadd protocol without changing stored results."""
    selected = {coadd_option_key(r) for r in chosen if r["model_id"] == "coadd"}
    options = {}
    for row in candidates:
        if row["model_id"] != "coadd":
            options[row["id"]] = row
            continue
        key = coadd_option_key(row)
        if key in selected:
            continue
        old = options.get(key)

        def rank(r):
            return (
                r["id"] in recommended,
                sum(v == "ready" for v in r.get("components", {}).values()),
                len(r.get("preview", {})),
                r["id"],
            )

        if old is None or rank(row) > rank(old):
            options[key] = row
    return [r["id"] for r in options.values()]
