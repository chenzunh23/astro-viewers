"""Conservative scientific identities and explicit historical lineage mappings."""

import re
from astro_viewer.catalog import compact
from .store import identity

RUN_PATTERN = r"20\d{2}-\d{2}-\d{2}_\d{6}_[A-Za-z0-9_.-]+"


def semantic_config(config):
    if isinstance(config, dict):
        return {
            k: semantic_config(v)
            for k, v in config.items()
            if k
            not in (
                "binary_path",
                "runtime_abi",
                "data_root",
                "checkpoint",
                "manifest",
                "host_sep_workers",
            )
        }
    if isinstance(config, list):
        return [semantic_config(v) for v in config]
    return config


def source_for(entry, series, provenance):
    arm, k = series["model"], series["k"]
    inputs = provenance.get("inputs", {})
    if isinstance(inputs, list):
        if arm == "asteris":
            return provenance.get("frozen_baseline", {})
        index = 1 if arm == "h2_coadd8" else 0
        return inputs[min(index, len(inputs) - 1)] if inputs else {}
    keys = [series.get("source"), f"k{k}_{arm}", f"{arm}:k{k}", f"{arm}_n{k}", f"b{k}_{arm}", arm]
    if arm == "asteris_coadd":
        keys += [f"asteris_n{k}", f"b{k}_asteris", "asteris", f"asteris:k{k}"]
    if arm == "coadd":
        keys += [f"single_n{k}", f"single:k{k}", f"k{k}_coadd", "kda", "single", "h2"]
    for key in keys:
        if key and key in inputs:
            return inputs[key]
    return {}


def metadata(source):
    if not isinstance(source, dict):
        return {}
    value = source.get("metadata") or source.get("source") or source
    if not isinstance(value, dict):
        return {}
    # Prefix exports nest immutable inference provenance one level further.
    nested = value.get("inference", {})
    return {**value, **(nested if isinstance(nested, dict) else {})}


def describe(entry, series, source, config, *, model_lookup=None):
    arm, k = series["model"], int(series["k"])
    meta = metadata(source)
    checkpoint = meta.get("checkpoint")
    nested = meta.get("source", {})
    nested = nested if isinstance(nested, dict) else {}
    checkpoint = checkpoint or nested.get("checkpoint_origin") or nested.get("checkpoint")
    path = checkpoint if isinstance(checkpoint, str) else ""
    runs = re.findall(RUN_PATTERN, path)
    run_id = runs[0] if runs else None
    mapped = config.get("run_models", {}).get(run_id)
    label = entry.get("models", {}).get(arm, arm)
    step = meta.get("microstep", meta.get("step", nested.get("step")))
    if step is None:
        m = re.search(r"step[_ ]([\d,]+)", path or label, re.I)
        if m:
            step = int(m[1].replace(",", ""))
    baseline = "coadd" in arm.lower() or arm in ("input_mean8",)
    # Direct/coadd8 model predictions are not coadd producers.
    if arm.endswith("_coadd8") or arm in ("h2_coadd8",):
        baseline = False
    weights = meta.get("model_sha256") or nested.get("model_sha256")
    if isinstance(checkpoint, dict):
        weights = (
            checkpoint.get("canonical_model_sha256")
            or checkpoint.get("checkpoint_sha256")
            or weights
        )
        path = checkpoint.get("checkpoint", "")
    weights = source.get("checkpoint_identity", {}).get("model_sha256", weights)
    weights = config.get("weight_equivalences", {}).get(weights, weights)
    if path:
        runs = re.findall(RUN_PATTERN, path)
        run_id = runs[0] if runs else None
        mapped = config.get("run_models", {}).get(run_id)
        if step is None:
            match = re.search(r"step[_ ]([\d,]+)", path, re.I)
            if match:
                step = int(match[1].replace(",", ""))
    original_weights = weights
    weights = config.get("checkpoint_weights", {}).get(path, weights)
    if baseline:
        model = dict(id="coadd", label="Coadd", family="Coadd", verified=True, training={})
    elif mapped:
        # Live registrations live in the model store, not the bootstrap config.
        model = dict(model_lookup(mapped) if model_lookup else config["models"][mapped], id=mapped)
    elif run_id:
        model = dict(
            id=identity("model", run_id),
            label=re.sub(r"\s*·?\s*step[\s\d,.kK]+", "", label).strip(" ·"),
            family=meta.get("model_family", "历史模型"),
            verified=True,
            training={"run_id": run_id},
        )
    elif isinstance(checkpoint, dict) and weights:
        model = dict(
            id=identity("model", weights),
            label=checkpoint.get("official_model", label),
            family="ASTERIS" if "asteris" in arm else "固定模型",
            verified=True,
            training=compact(checkpoint),
        )
    else:
        model = dict(
            id=identity("model", [entry.get("experiment_id", entry["id"]), arm]),
            label=label,
            family="待核验历史模型",
            verified=False,
            training={},
        )
    # Coadd has no checkpoint. Unknown identity never merges solely on a step number.
    ckpt = (
        None
        if baseline
        else dict(
            id=identity("checkpoint", [model["id"], step, weights or path or entry["id"]]),
            model_id=model["id"],
            step=step,
            weights=weights,
            path=path,
            verified=bool(weights),
            source_microstep=meta.get("microstep"),
            source_weights=original_weights,
        )
    )
    manifest_sha = meta.get("manifest_sha256") or meta.get("source_identity", {}).get(
        "manifest_sha256"
    )
    canonical = config.get("manifest_equivalences", {}).get(manifest_sha, manifest_sha)
    case_id = (
        identity("case", [canonical, k, entry.get("population")])
        if canonical
        else identity("case", [entry.get("experiment_id", entry["id"]), k])
    )
    data_key = config.get("manifest_datasets", {}).get(
        canonical, canonical or entry.get("experiment_id", entry["id"])
    )
    dataset = dict(
        id=identity("dataset", data_key),
        label=config.get("dataset_labels", {}).get(data_key, entry["title"]),
        bands=entry.get("bands", []),
        verified=bool(canonical),
    )
    case = dict(
        id=case_id,
        dataset_id=dataset["id"],
        k=k,
        kind="mock",
        label=f"{dataset['label']} · K={k}",
        verified=bool(canonical),
        manifest_sha256=canonical,
        population=entry.get("population"),
    )
    restoration = (
        meta.get("restoration")
        or meta.get("model_input_policy")
        or (entry.get("model_policies") or {}).get(arm)
    )
    inference = dict(
        kind="inference",
        policy=restoration,
        preprocessing=meta.get("inference_preprocessing"),
        precision=meta.get("precision"),
        representation=meta.get("input_representation"),
        network_frames=meta.get("network_frames"),
        source_policy=meta.get("source_identity", {}).get("preprocessing"),
    )
    if baseline:
        from .baselines import policy_for

        baseline_policy = policy_for(source, k)
        inference = dict(
            kind="inference",
            policy="input arithmetic coadd",
            precision="float32",
            input_identity=canonical,
            preprocessing=meta.get("inference_preprocessing"),
            source_policy=meta.get("source_identity", {}).get("preprocessing"),
        )
        if baseline_policy:
            inference = dict(kind="inference", input_identity=canonical, **baseline_policy)
    if not any(inference.get(x) for x in ("policy", "preprocessing", "representation")):
        inference["unverified_scope"] = [entry.get("experiment_id", entry["id"]), arm]
    inference["id"] = identity("inference", inference)
    route = (
        "coadd"
        if baseline
        else (
            "coadd→8"
            if (
                "coadd8" in arm
                or (inference.get("source_policy") or {}).get("coadd_to8")
                or (inference.get("network_frames") == 8 and k > 8)
            )
            else "direct"
        )
    )
    return model, ckpt, dataset, case, inference, route
