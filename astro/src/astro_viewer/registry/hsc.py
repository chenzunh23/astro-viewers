"""Read completed HSC production hooks without re-evaluation or image copies."""

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from omegaconf import OmegaConf

from astro_viewer.catalog import contained, digest, file_hash, read_json
from mock_test_pipeline.jwst.forced_boxplots import forced_boxplot_records
from mock_test_pipeline.hsc_truth import CONTRACT, TRUTH_DEFINITION

LEGACY_CONTRACT = "fixed3x3_t0.5_a15_r5_legacy_annulus_gt_bins"
EVALUATION = dict(
    suite="hsc_h2_sep",
    version=1,
    zeropoint=27,
    kernel=[[0.0625, 0.125, 0.0625], [0.125, 0.25, 0.125], [0.0625, 0.125, 0.0625]],
    threshold=0.5,
    minarea=15,
    deblend_nthresh=64,
    deblend_cont=0.0001,
    aperture_radius=5,
    aperture_method="center",
    annulus=[10, 15],
    photometry_background=dict(box=32, filter=3),
    detection_background=dict(box=31, filter=3),
    match_radius_arcsec=0.5,
    matching="nearest_unique_before_mask_filter",
    axes="GT magnitude for TP; measured magnitude for FP",
    depth_crossing="first_downward",
)
BASELINE = dict(policy="hsc_two_pass_sigma_clipped_weighted_coadd_v1", comparison_eligible=True)


def fingerprint(step):
    paths = [step / n for n in ("status.json", "curves.json", "truth.parquet", "baseline.json")]
    paths += sorted(step.glob("catalogs/*/*.parquet"))
    paths += sorted(step.glob("previews/*/*.fits"))
    paths += sorted(step.glob("*_fullfield/*"))
    return digest([(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths if p.is_file()])


def raw_field_records(registry, field, metadata, preprocessing):
    """Register raw science/mask products with their actual input and merge identity."""
    alias = "hsc-raw-field-" + digest(str(field))[:20]
    registry.catalog.roots[alias] = str(field)
    products = {
        name: registry.catalog.add(alias, name + ".fits", format="fits")
        for name in (
            "prediction",
            "coadd",
            "coverage",
            "valid_mask",
            "observation_mask",
            "mask",
            "input_active_mask",
        )
    }
    inputs = dict(
        field=field.name,
        shape=metadata["shape"],
        selected_visits=metadata["selected_visits"],
        frame_indices=metadata["selected_visits"],
        source_pool=str(Path(metadata["raw_inputs"][0]["path"]).parent),
        source_pool_sha256=digest(
            [metadata["raw_inputs"], metadata["frozen_pack_manifest_sha256"]]
        ),
        crop_xyxy=metadata["crop_xyxy"],
        input_policy=metadata["input_policy"],
    )
    profile = {
        key: metadata[key]
        for key in (
            "contributor_selection",
            "bad_mask_planes",
            "patch_size",
            "stride",
            "spatial_merge",
            "tukey_alpha",
            "tukey_min_val",
            "temporal_output_merge",
            "prediction_support_policy",
            "variance_policy",
        )
    }
    profile["preprocessor"] = preprocessing
    coadd_profile = dict(
        contributor_selection=metadata["contributor_selection"],
        bad_mask_planes=metadata["bad_mask_planes"],
        merge="accepted-pixel frozen scalar-weighted coadd",
        variance_policy=metadata["variance_policy"],
    )
    return [
        dict(
            name=field.name + "/" + name + " · raw visits",
            resource=products[name],
            model=arm,
            k=len(metadata["selected_visits"]),
            field_input=inputs,
            field_profile=profile if arm == "prediction" else coadd_profile,
            support_resources={
                key: products[key]
                for key in (
                    "coverage",
                    "observation_mask",
                    "mask",
                    "input_active_mask",
                )
            },
        )
        for name, arm in (
            ("coadd", "coadd"),
            ("prediction", "prediction"),
            ("coverage", "coadd"),
            ("valid_mask", "coadd"),
        )
    ]


def build_entry(registry, step, spec, lane, *, fullfield_root=None):
    status_path = step / "status.json"
    if not status_path.exists():
        return None
    status = read_json(status_path)
    if status.get("status") != "succeeded":
        return None
    if status.get("scientific_contract") not in {CONTRACT, LEGACY_CONTRACT}:
        raise ValueError("Unsupported HSC scientific contract")
    artifacts = step.parent.parent
    cfg = OmegaConf.to_container(OmegaConf.load(artifacts / "resolved_config.yaml"), resolve=True)
    hook = cfg["train"]["full_mocktest"]
    count = status["groups"]
    if status.get("subset"):
        if not spec.get("allow_preflight", False):
            return None
    elif count != hook["expected_trace_count"]:
        raise ValueError("Incomplete HSC formal population")
    checkpoint = contained(artifacts, Path(status["checkpoint"]).relative_to(artifacts))
    if checkpoint.stem != f"step_{status['microstep']:09d}":
        raise ValueError("HSC checkpoint/step mismatch")
    truth = pd.read_parquet(step / "truth.parquet").sort_values("src_id").reset_index(drop=True)
    curves = read_json(step / "curves.json")
    evaluation = dict(EVALUATION)
    if status["scientific_contract"] == CONTRACT:
        if curves.get("truth_definition") != TRUTH_DEFINITION:
            raise ValueError("HSC corrected curves have wrong GT definition")
        if not (truth.truth_definition == TRUTH_DEFINITION).all():
            raise ValueError("HSC corrected truth has wrong aperture")
        np.testing.assert_allclose(truth.mag, 27 - 2.5 * np.log10(truth.flux), atol=1e-12)
        truth_meta = read_json(step / "truth_metadata.json")
        if truth_meta["definition"] != TRUTH_DEFINITION:
            raise ValueError("HSC GT metadata mismatch")
        evaluation.update(version=2, truth_definition=TRUTH_DEFINITION)
    else:
        evaluation.update(truth_definition="nominal_total_flux_legacy_mismatch")
    if (
        truth.src_id.duplicated().any()
        or truth.image_id.nunique() != count
        or curves["groups"] != count
    ):
        raise ValueError("HSC truth population mismatch")
    centers = np.asarray(curves["bin_centers"])
    edges = np.r_[centers - 0.125, centers[-1] + 0.125]
    np.testing.assert_array_equal(np.histogram(truth.mag, edges)[0], curves["gt_counts"])
    bins = [dict(mag_min=float(a), mag_max=float(b)) for a, b in zip(edges[:-1], edges[1:])]
    baseline = contained(
        artifacts, Path(read_json(step / "baseline.json")["path"]).relative_to(artifacts)
    )
    if read_json(baseline / "complete.json")["groups"] != count:
        raise ValueError("Incomplete HSC baseline")
    # The frozen truth and data identity are independent of the checkpoint/run.
    data_sha = digest(
        dict(zarr_root=hook["zarr_root"], truth_sha256=file_hash(step / "truth.parquet"))
    )
    registry.config.setdefault("dataset_labels", {})[
        data_sha
    ] = f"HSC · historical {count:,} groups · K=8"
    label = registry.store.get("models", spec["model_id"])["label"]
    meta = dict(
        checkpoint=str(checkpoint),
        model_sha256=file_hash(checkpoint),
        microstep=status["microstep"],
        manifest_sha256=data_sha,
        groups=count,
        model_family="HSC SUSAN" if cfg["model"]["name"] == "Susan" else "HSC H/2",
        network_frames=8,
        input_representation=cfg["data"]["input_representation"],
        precision="bf16",
        inference_preprocessing=cfg["train"]["preprocessor"],
        restoration="HSC clamp/background and sigma-clipped weighted residual",
        coadd_baseline=BASELINE,
        summary=dict(groups=count, configuration=evaluation),
        source_identity=dict(
            zarr_root=hook["zarr_root"], truth_sha256=file_hash(step / "truth.parquet")
        ),
    )
    entry = dict(
        id="registered:" + digest([spec["id"], str(step)]),
        experiment_id=spec["model_id"],
        title=label,
        tag=f"step {status['microstep']} · K=8",
        kind="scaling",
        ks=[8],
        date=datetime.fromtimestamp(status_path.stat().st_mtime, timezone.utc).date().isoformat(),
        bands=["HSC-I"],
        image_shape_yx=[256, 256],
        models=dict(coadd="Coadd", prediction=label),
        coordinates=dict(catalog="FITS 1-based XY", image="native pixels"),
        groups_data={},
        fullfield=[],
        fullfield_provenance={},
        component_errors={},
    )
    if status.get("subset"):
        entry["population"] = ["subset", sorted(int(g) for g in truth.image_id.unique())]
    alias = "hsc-" + digest(str(step))[:20]
    registry.catalog.roots[alias] = str(step)

    def image(path):
        return registry.catalog.add(alias, path.relative_to(step), format="fits")

    series, boxes, depths, tables = {}, {}, [], {}
    for source_arm, arm in (("noisy", "coadd"), ("denoised", "prediction")):
        directory = baseline if arm == "coadd" else step / "catalogs" / source_arm
        matched = pd.read_parquet(directory / "matched.parquet")
        unmatched = pd.read_parquet(directory / "unmatched.parquet")
        forced = (
            pd.read_parquet(directory / "forced.parquet")
            .sort_values("src_id")
            .reset_index(drop=True)
        )
        if forced.src_id.duplicated().any():
            raise ValueError("Duplicate HSC forced truth")
        np.testing.assert_array_equal(forced.src_id, truth.src_id)
        np.testing.assert_array_equal(forced.image_id, truth.image_id)
        np.testing.assert_array_equal(forced.truth_mag, truth.mag)
        np.testing.assert_array_equal(forced.truth_flux, truth.flux)
        np.testing.assert_allclose(
            forced.relative_flux_error, (forced.FLUX_APER - truth.flux) / truth.flux, rtol=1e-13
        )
        forced["detected"] = forced.src_id.isin(matched.matched_idx)
        forced["MAG_APER"] = forced.truth_mag
        forced["fractional_error"] = forced.relative_flux_error
        data = curves["arms"][source_arm]
        np.testing.assert_array_equal(
            np.histogram(truth.set_index("src_id").loc[matched.matched_idx].mag, edges)[0],
            data["tp"],
        )
        np.testing.assert_array_equal(np.histogram(unmatched.ABMAG_APER, edges)[0], data["fp"])
        rows = []
        for i, b in enumerate(bins):
            gt, tp, fp = int(curves["gt_counts"][i]), int(data["tp"][i]), int(data["fp"][i])
            row = dict(**b, mag_center=float(centers[i]), GT=gt, TP=tp, FP=fp, FN=gt - tp)
            for metric, numerator, denominator in (
                ("completeness", tp, gt),
                ("purity", tp, tp + fp),
                ("f1", 2 * tp, gt + tp + fp),
            ):
                expected = numerator / denominator if denominator else None
                if expected is None:
                    assert data[metric][i] is None
                else:
                    np.testing.assert_allclose(data[metric][i], expected, rtol=1e-13)
                row[metric] = data[metric][i]
            rows.append(row)
        series[f"k8_{arm}"] = dict(k=8, model=arm, rows=rows)
        boxes[f"k8_{arm}"] = dict(k=8, model=arm, rows=forced_boxplot_records(forced, bins))
        for metric, field in (("C90", "completeness"), ("P90", "purity"), ("F1-90", "f1")):
            value, ref = data["depths"][field], curves["arms"]["noisy"]["depths"][field]
            depths.append(
                dict(
                    k=8,
                    model=arm,
                    metric=metric,
                    absolute_depth=value,
                    coadd_depth=ref,
                    gain=value - ref if value is not None and ref is not None else None,
                )
            )
        tables[arm] = (matched, unmatched, forced)
    common = dict(
        evaluation_groups=count,
        truth_sources=len(truth),
        magnitude_range=[float(edges[0]), float(edges[-1])],
    )
    entry["statistics"] = {
        "all": dict(
            curves=registry.json(dict(series=series, **common)),
            forced_boxplots=registry.json(dict(series=boxes, **common)),
            summary=registry.json(dict(rows=depths, **common)),
        )
    }
    entry["provenance"] = registry.json(dict(inputs=dict(coadd=meta, prediction=meta)))
    for preview in sorted((step / "previews").iterdir()):
        gid = int(preview.name)
        gt = truth[truth.image_id == gid]
        gt_rows = [
            dict(
                truth_index=int(r.src_id),
                X_IMAGE=float(r.center_x + 1),
                Y_IMAGE=float(r.center_y + 1),
                MAG_APER=float(r.mag),
                FLUX_APER=float(r.flux),
            )
            for r in gt.itertuples()
        ]
        record = dict(truth=registry.json(dict(truth=gt_rows, aperture_radius_pixels=5)), panels={})
        for source_arm, arm in (("noisy", "coadd"), ("denoised", "prediction")):
            matched, unmatched, forced = tables[arm]
            catalog = []
            for fp, frame in ((False, matched), (True, unmatched)):
                for r in frame[frame.image_id == gid].itertuples():
                    catalog.append(
                        dict(
                            detection_id=len(catalog),
                            X_IMAGE=r.X_IMAGE,
                            Y_IMAGE=r.Y_IMAGE,
                            MAG_APER=r.ABMAG_APER,
                            FLUX_APER=r.FLUX_APER,
                            fp=fp,
                            fp_retained=fp,
                            truth_index=None if fp else int(r.matched_idx),
                        )
                    )
            matched_ids = {r["truth_index"]: r["detection_id"] for r in catalog if not r["fp"]}
            forced_rows = [
                dict(
                    truth_index=int(r.src_id),
                    X_IMAGE=r.X_IMAGE,
                    Y_IMAGE=r.Y_IMAGE,
                    MAG_APER=r.truth_mag,
                    FLUX_APER=r.truth_flux,
                    forced_flux=r.FLUX_APER,
                    fractional_error=r.relative_flux_error,
                    detected=bool(r.detected),
                    detection_id=matched_ids.get(int(r.src_id), -1),
                )
                for r in forced[forced.image_id == gid].itertuples()
            ]
            key = f"k8_{arm}"
            panel = dict(
                k=8,
                model=arm,
                group_id=gid,
                aperture_radius_pixels=5,
                image=dict(shape=[256, 256], format="fits"),
                catalogs=catalog,
                forced=forced_rows,
                counts=dict(
                    tp=len(matched_ids),
                    fp_retained=sum(r["fp"] for r in catalog),
                    fp_excluded=0,
                    detections=len(catalog),
                ),
            )
            record["panels"][key] = dict(
                k=8,
                model=arm,
                metadata=registry.json(panel),
                image=image(preview / f"{source_arm}.fits"),
            )
        entry["groups_data"][str(gid)] = record
    entry["groups"] = [int(g) for g in entry["groups_data"]]
    for field in sorted((fullfield_root or step).glob("*_fullfield")):
        fm = read_json(field / "metadata.json")
        entry["fullfield_provenance"][field.name] = fm
        if fm.get("schema") == "hsc.raw_full_field.v1":
            if fm.get("checkpoint_sha256", meta["model_sha256"]) != meta["model_sha256"]:
                raise ValueError("Full-field checkpoint differs from mock evaluation")
            entry["fullfield"].extend(
                raw_field_records(registry, field, fm, cfg["train"]["preprocessor"])
            )
            continue
        for name, arm in (
            ("coadd", "coadd"),
            ("prediction", "prediction"),
            ("coverage", "coadd"),
            ("valid_mask", "coadd"),
        ):
            entry["fullfield"].append(
                dict(
                    name=field.name + "/" + name,
                    resource=image(field / f"{name}.fits"),
                    k=8,
                    model=arm,
                    field_input=dict(
                        field=field.name,
                        shape=fm["shape"],
                        selected_visits=fm["selected_visits"],
                        source_pool=hook["full_field"]["pack_dir"],
                        source_pool_sha256=digest(
                            [hook["full_field"]["pack_dir"], file_hash(cfg["data"]["index_id"])]
                        ),
                        frame_indices=fm["selected_visits"],
                    ),
                    field_profile=dict(
                        preprocessing=cfg["train"]["preprocessor"],
                        spatial_merge=fm["spatial_merge"],
                    ),
                )
            )
    return entry
