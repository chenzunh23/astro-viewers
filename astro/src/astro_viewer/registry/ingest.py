"""Explicit registered-run adapter. No inference, SEP, or science-image copies."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
import time

import numpy as np
import pandas as pd
from astropy.stats import sigma_clip

from astro_viewer.catalog import contained, digest, file_hash, read_json
from astro_viewer.statistics import curve_records, crossing90, full_truth_bins, validate_panel
from mock_test_pipeline.jwst.forced_boxplots import forced_boxplot_records, validate_forced
from mock_test_pipeline.jwst.photometry import ZEROPOINT
from .store import encoded


def resolve_run(catalog, run_id):
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}_\d{6}_[A-Za-z0-9_.-]+", run_id):
        raise ValueError("Invalid managed run ID")
    # Resolver is isolated from identities and browser; supports configured root relocations.
    day = run_id[:10]
    path = contained(catalog.roots["runs"], f"{day[:4]}/{day[:7]}/{day}/{run_id}")
    if not path.is_dir():
        raise FileNotFoundError(run_id)
    return path


def inventory(catalog, spec):
    found = []
    for run in spec["run_ids"]:
        base = resolve_run(catalog, run) / "artifacts/validation_fullmock"
        for lane in spec["lanes"]:
            parent = base if lane == "flat" else base / lane
            for step in sorted(parent.glob("step_*")):
                if step.is_dir():
                    found.append((step, run, lane))
    return found


def stamp(step):
    names = [
        "metadata.json",
        "status.json",
        "evaluation/summary.json",
        "evaluation/curves.parquet",
        "evaluation/forced.parquet",
        "evaluation/truth.parquet",
        "evaluation/groups.parquet",
        "evaluation/viewer/viewer_complete.json",
        "evaluation/viewer/site/data/manifest.json",
    ]
    names += [str(p.relative_to(step)) for p in sorted(step.glob("*_fullfield/manifest.json"))]
    return digest(
        [
            (name, (step / name).stat().st_size, (step / name).stat().st_mtime_ns)
            for name in names
            if (step / name).is_file()
        ]
    )


def build_entry(registry, step, spec, lane):
    meta = read_json(step / "metadata.json")
    status = read_json(step / "status.json")
    if status.get("status") != "succeeded":
        return None
    evaluation = step / "evaluation"
    summary = read_json(evaluation / "summary.json")
    if status.get("model_sha256") != meta.get("model_sha256"):
        raise ValueError("Status/model identity mismatch")
    manifest = Path(meta["manifest"])
    if file_hash(manifest) != meta["manifest_sha256"]:
        raise ValueError("Input manifest changed")
    input_doc = read_json(manifest)
    k = input_doc.get("prefix_frames", input_doc.get("frames_per_group"))
    if k is None:
        raise ValueError("Missing input frame count")
    curves = pd.read_parquet(evaluation / "curves.parquet")
    truth = pd.read_parquet(evaluation / "truth.parquet")
    if len(truth) != summary["rows"]["truth"] or truth.group_id.nunique() != summary["groups"]:
        raise ValueError("Incomplete evaluation tables")
    expected_groups = input_doc.get("groups_count", len(input_doc.get("groups", [])))
    if summary["groups"] != 10 and summary["groups"] != expected_groups:
        raise ValueError("Formal population differs from its input manifest")
    forced = pd.read_parquet(evaluation / "forced.parquet")
    arm = summary["prediction_arm"]
    valid = validate_forced(forced, truth, ("coadd", arm))
    bands = list(truth.band.unique())
    bins = full_truth_bins(curve_records(curves, "coadd"), truth.MAG_APER)
    with registry.lock:
        model_label = registry.store.get("models", spec["model_id"])["label"]
    entry = dict(
        id="registered:" + digest([spec["id"], str(step)]),
        experiment_id=spec["model_id"],
        title=model_label,
        tag=f"step {meta['microstep']} · {lane}",
        date=datetime.fromtimestamp((step / "status.json").stat().st_mtime, timezone.utc)
        .date()
        .isoformat(),
        kind="scaling",
        ks=[int(k)],
        bands=bands,
        models={"coadd": "Coadd", arm: model_label},
        groups_data={},
        fullfield=[],
        fullfield_provenance={},
        aperture_depths={"all": []},
        model_policies={arm: meta.get("restoration")},
        image_shape_yx=input_doc.get("image_shape_yx"),
        coordinates={},
    )
    if summary["groups"] < 100:
        entry["population"] = ["subset", sorted(int(v) for v in truth.group_id.unique())]
    raw = []
    series = {}
    boxes = {}
    coadd_rows = curve_records(curves, "coadd")
    for model in ("coadd", arm):
        key = f"k{k}_{model}"
        rows = curve_records(curves, model)
        series[key] = dict(k=k, model=model, rows=rows)
        boxes[key] = dict(k=k, model=model, rows=forced_boxplot_records(valid[model], bins))
        for metric, field in [("C90", "completeness"), ("P90", "purity"), ("F1-90", "f1")]:
            value = crossing90(rows, field)
            ref = crossing90(coadd_rows, field)
            raw.append(
                dict(
                    k=k,
                    model=model,
                    metric=metric,
                    absolute_depth=value,
                    coadd_depth=ref,
                    gain=value - ref if value is not None and ref is not None else None,
                )
            )
    noise = pd.read_parquet(
        evaluation / "groups.parquet", filters=[("arm", "==", "coadd")]
    ).noise.to_numpy()
    if not np.isfinite(noise).all() or np.any(noise <= 0):
        raise ValueError("Invalid coadd noise")
    sigma = float(np.mean(sigma_clip(noise, sigma=3, masked=False)))
    entry["aperture_depths"]["all"] = [
        dict(
            k=k,
            model="coadd",
            key=f"k{k}_coadd",
            depth3=float(ZEROPOINT - 2.5 * np.log10(3 * sigma)),
            depth5=float(ZEROPOINT - 2.5 * np.log10(5 * sigma)),
            sigma_aperture=sigma,
            groups=len(noise),
        )
    ]
    common = dict(
        evaluation_groups=summary["groups"],
        truth_sources=len(truth),
        magnitude_range=[coadd_rows[0]["mag_min"], coadd_rows[-1]["mag_max"]],
    )
    entry["statistics"] = {
        "all": {
            "curves": registry.json(dict(series=series, **common)),
            "forced_boxplots": registry.json(dict(series=boxes, **common)),
            "summary": registry.json(dict(rows=raw, **common)),
        }
    }
    meta = {**meta, "evaluation": str(evaluation), "summary": summary}
    entry["provenance"] = registry.json({"inputs": {arm: meta, "coadd": meta}})
    alias = "registered-" + digest(str(step))[:20]
    registry.catalog.roots[alias] = str(step)

    def add(path, **interpretation):
        return registry.catalog.add(alias, Path(path).relative_to(step), **interpretation)

    viewer = evaluation / "viewer"
    site = viewer / "site"
    entry["component_errors"] = {}
    try:
        if (viewer / "viewer_complete.json").is_file():
            complete = read_json(viewer / "viewer_complete.json")
            if complete.get("status") == "complete":
                if file_hash(site / "data/manifest.json") != complete["manifest_sha256"]:
                    raise ValueError("Viewer manifest incomplete")
                for gspec in read_json(site / "data/manifest.json")["groups"]:
                    g = read_json(contained(site, gspec["metadata"]))
                    gid = str(g["group_id"])
                    entry["coordinates"] = g["coordinates"]

                    def raster(desc):
                        path = contained(site, desc["path"])
                        if desc.get("sha256") and file_hash(path) != desc["sha256"]:
                            raise ValueError("Raster changed")
                        return add(path, dtype=desc["dtype"], shape=desc["shape"])

                    record = dict(
                        truth=registry.json(
                            dict(
                                truth=g["truth"],
                                image=g["images"]["truth"],
                                aperture_radius_pixels=g.get("aperture_radius_pixels"),
                            )
                        ),
                        truth_image=raster(g["images"]["truth"]),
                        panels={},
                    )
                    for model in ("coadd", arm):
                        validate_panel(g, model, site)
                        payload = dict(
                            key=f"k{k}_{model}",
                            k=k,
                            model=model,
                            group_id=int(gid),
                            aperture_radius_pixels=g.get("aperture_radius_pixels"),
                            image=g["images"][model],
                            segmentation=g["segmentations"][model],
                            **{
                                field: g[field][model] for field in ("catalogs", "forced", "counts")
                            },
                        )
                        record["panels"][f"k{k}_{model}"] = dict(
                            k=k,
                            model=model,
                            metadata=registry.json(payload),
                            image=raster(g["images"][model]),
                            segmentation=raster(g["segmentations"][model]),
                        )
                    entry["groups_data"][gid] = record
    except (ValueError, KeyError, OSError) as error:
        entry["groups_data"] = {}
        entry["component_errors"]["mock"] = str(error)
    try:
        for full in sorted(step.glob("*_fullfield")):
            if not (full / "manifest.json").is_file():
                continue
            fm = read_json(full / "manifest.json")
            if fm.get("status") != "succeeded":
                continue
            if fm.get("model_sha256") != meta["model_sha256"]:
                raise ValueError("Full-field checkpoint differs")
            entry["fullfield_provenance"][full.name] = fm
            for name, sha in fm.get("fits_sha256", {}).items():
                p = contained(full, name)
                if file_hash(p) != sha:
                    raise ValueError("Full-field hash mismatch")
                entry["fullfield"].append(
                    dict(
                        name=full.name + "/" + p.stem,
                        resource=add(p, format="fits"),
                        k=int(k),
                        model="coadd" if "coadd" in p.stem else arm,
                        field_input={
                            "source_pool_sha256": fm.get("source_pool_sha256"),
                            "frame_indices": (
                                list(range(168))
                                if name.startswith("all168_")
                                else fm.get("frame_indices")
                            ),
                            "shape": fm.get("shape"),
                            "field": full.name,
                        },
                        field_profile={
                            key: fm.get(key)
                            for key in ("normalization", "tiling", "precision", "spatial_attention")
                        },
                    )
                )
    except (ValueError, KeyError, OSError) as error:
        entry["fullfield"] = []
        entry["component_errors"]["fullfield"] = str(error)
    entry["groups"] = [int(g) for g in entry["groups_data"]]
    return entry


def refresh(registry, registration_id=None):
    # Serialize writers, but do not lock HTTP readers during expensive Parquet preparation.
    if not hasattr(registry, "refresh_lock"):
        registry.refresh_lock = threading.Lock()
    if not registry.refresh_lock.acquire(blocking=False):
        return {"status": "busy"}
    changes = []
    try:
        with registry.lock:
            specs = registry.registrations()
        for spec in specs:
            if spec.get("paused") or (registration_id and spec["id"] != registration_id):
                continue
            from . import hsc

            builder = hsc.build_entry if spec["adapter"] == "hsc_fullmock" else build_entry
            fingerprint_for = hsc.fingerprint if spec["adapter"] == "hsc_fullmock" else stamp
            errors = []
            if spec["adapter"] == "hsc_fullmock":
                from .hsc_visual import refresh_visuals

                visual_changes, visual_errors = refresh_visuals(registry, spec)
                changes.extend(visual_changes)
                errors.extend(visual_errors)
            try:
                candidates = inventory(registry.catalog, spec)
            except (ValueError, OSError) as error:
                candidates = []
                errors.append({"error": str(error)})
            for step, run, lane in candidates:
                fingerprint = fingerprint_for(step)
                with registry.lock:
                    old = registry.store.db.execute(
                        "SELECT fingerprint,document FROM candidates "
                        "WHERE registration_id=? AND source=?",
                        (spec["id"], str(step)),
                    ).fetchone()
                if old and old[0] == fingerprint and json.loads(old[1]).get("status") == "ready":
                    continue
                try:
                    entry = builder(registry, step, spec, lane)
                    if entry is None:
                        continue
                    if fingerprint_for(step) != fingerprint:
                        raise ValueError("Files changed during import; retry next poll")
                    with registry.lock, registry.store.db:
                        registry.config.setdefault("run_models", {})[run] = spec["model_id"]
                        ids = registry.ingest_entry(entry)
                        registry.store.db.execute(
                            "INSERT OR REPLACE INTO candidates VALUES(?,?,?,?)",
                            (
                                spec["id"],
                                str(step),
                                fingerprint,
                                encoded(
                                    {"status": "ready", "result_ids": ids, "time": time.time()}
                                ),
                            ),
                        )
                        registry.persist()
                        registry.store.set_meta("config", registry.config)
                        registry.store.bump()
                    changes.append({"source": str(step), "results": ids})
                    print("REGISTRY_IMPORTED", spec["id"], step.name, lane, flush=True)
                except (ValueError, KeyError, OSError, TypeError, AssertionError) as error:
                    errors.append({"source": str(step), "error": str(error)})
                    print("REGISTRY_PENDING", spec["id"], step.name, str(error), flush=True)
            with registry.lock, registry.store.db:
                row = registry.store.db.execute(
                    "SELECT document FROM registrations WHERE id=?", (spec["id"],)
                ).fetchone()
                doc = json.loads(row[0])
                doc.update(
                    last_check=datetime.now(timezone.utc).isoformat(), last_error=errors or None
                )
                registry.store.db.execute(
                    "UPDATE registrations SET document=? WHERE id=?", (encoded(doc), spec["id"])
                )
        return {"status": "complete", "changes": changes}
    finally:
        registry.refresh_lock.release()


def start_poller(registry, seconds=60):
    stop = threading.Event()

    def loop():
        while not stop.wait(seconds):
            try:
                refresh(registry)
            except Exception as error:
                print("REGISTRY_REFRESH_ERROR", str(error), flush=True)

    threading.Thread(target=loop, daemon=True, name="registered-runs").start()
    return stop
