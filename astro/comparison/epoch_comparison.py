"""Run and publish the frozen Astro Viewer SAM comparison."""
import argparse
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
import fcntl
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock

import numpy as np
import torch
from astropy.io import fits
from astropy.wcs import WCS

from materialize import (
    OUT, AbellAccess, CosmosAccess, DEFAULT_ABELL_PLAN, DEFAULT_COSMOS_ROOT,
    confidence_maps, decode_masks, detection_rows, infer_cellect, json_number,
    legacy_module, load_cellect_model, mask_union, sample_original_background, select_band_outputs, write_fits,
)
from astro_train_zarr_data import PatchZarrReader
from eval.hsctiles.browser_zarr import exact_index, frame_stores, read_rgb
from preprocessing.dataset_inputs import image_hdu
from preprocessing.image_processing import ImagePreparationConfig, prepare_image
from preprocessing.utils.image import hsc_surface_brightness_factor
from preprocessing.utils import nan_boundaries
from prepare_instance_layers import encode

DATA = Path(os.environ.get('ASTRO_VIEWER_ANALYSIS_ROOT', '/data/czh23/analysis')).expanduser()
OLD = DATA / "2026-11/2026-11-09"
TRAIN = DATA / "2026-12/2026-12-05/compact_injection_training"
OLD_HSC = OLD / "training_zarr_hsc_manhattan_coordinate_fixed/compressed_zarr"
OLD_SKY = OLD / "training_zarr_space_uncover_blue_manhattan/compressed_zarr"
NEW = TRAIN / "zarr"
PRODUCT = Path(os.environ.get('ASTRO_VIEWER_PRODUCT', OUT / 'epoch21_comparison')).expanduser()
CHECKPOINTS = {
    "sky_1109": ("sky", "天基 · Abell Blue 1109 · e21", Path("/data/czh23/ckpts/sam_vit_b_sky_dense_1109/epoch_0021.pt")),
    "sky_fusion_1111": ("sky", "天基 · Image Fusion 1111 · e21",
                        Path("/data/czh23/ckpts/sam_vit_b_sky_dense_confidence_fusion_constant_1111/epoch_0021.pt")),
    "sky_1205": ("sky", "天基 · Compact 1205 · e21", TRAIN / "training/space_blue_ordinal_compact_moment_1205/epoch_0021.pt"),
    "hsc_1111": ("hsc", "HSC · Mask fixed 1111 · e21", Path("/data/czh23/ckpts/sam_vit_b_hsc_mask_fixed_1111/epoch_0021.pt")),
    # The original directory was reused by the 1208 run. Never use its new
    # checkpoints under the old 1205 label.
    "hsc_1205": ("hsc", "HSC · Compact 1205 · e21", TRAIN / "training/hsc_new_mask_ordinal_compact_1205_archive_20261208/epoch_0021.pt"),
}
SPACE_1207 = DATA / "2026-12/2026-12-07/space_compact_1000_sep7/training"
REPLAY_1207 = OUT.parents[1] / "2026-12-08/astro_viewer_1207/replay"
REPLAY_1207_CKPTS = Path("/data/czh23/ckpts/space_blue_cumulative_fusion_1207_replay_20261208")
RUNS = {
    key: (family, label.removesuffix(" · e21"), (path.parent,))
    for key, (family, label, path) in CHECKPOINTS.items()
}
RUNS.update({
    "sky_1207": ("sky", "天基 · Compact 1207", (SPACE_1207 / "space_blue_ordinal_compact1000_sep7_1207",)),
    "sky_1207_cumulative": ("sky", "天基 · Cumulative Fusion 1207",
                           (SPACE_1207 / "space_blue_ordinal_compact_moment_1205", REPLAY_1207, REPLAY_1207_CKPTS)),
})
VERSION = 1
MASK_QUALITY = {
    "mask_pred_iou": "selected_pred_iou",
    "mask_stability": "stability_score",
    "mask_area": "selected_area",
}
# Keep identical sampled pixels to materialize.py, with contiguous FITS reads.
nan_boundaries._sampled_background = sample_original_background
SCALING_LOCKS = [Lock() for _ in range(16)]


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as handle:
        tmp = Path(handle.name)
        try:
            json.dump(value, handle, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            handle.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def file_identity(path):
    path = Path(path).resolve(strict=True)
    stat = path.stat()
    return [str(path), stat.st_size, stat.st_mtime_ns]


def checkpoint_identity(path):
    # A compatibility symlink installed during checkpoint migration must not
    # invalidate receipts made against its former, logical pathname.
    path = Path(path)
    logical = path.parent.resolve(strict=True) / path.name
    stat = logical.stat()
    return [str(logical), stat.st_size, stat.st_mtime_ns]


def signature(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:24]


def checkpoint_epoch(path):
    """Check the saved epoch, not just the file name (rolling last.pt changes)."""
    payload = torch.load(path, map_location="cpu", mmap=True, weights_only=False)
    return int(payload["epoch"]) + 1


def select_runs(keys, epoch, allow_missing=False):
    result = {}
    for key in dict.fromkeys(keys):
        family, label, roots = RUNS[key]
        candidates = [root / f"epoch_{epoch:04d}.pt" for root in roots]
        candidates += [root / marker for root in roots for marker in ("last.pt", "best.pt")]
        path = next((cp for cp in candidates if cp.is_file() and checkpoint_epoch(cp) == epoch), None)
        if path is None and not allow_missing:
            raise FileNotFoundError(f"{key}: no checkpoint at epoch {epoch} in {', '.join(map(str, roots))}")
        result[key] = (family, f"{label} · e{epoch}", path)
    return result


def checkpoint_spec(value):
    """Parse PATH or a display-only LABEL=PATH."""
    label, sep, path = value.partition("=")
    if sep and "/" not in label:
        label = label.strip()
        if not label or not path:
            raise argparse.ArgumentTypeError("Specify a non-empty LABEL=PATH or a checkpoint PATH")
        return label, Path(path).expanduser()
    if not value:
        raise argparse.ArgumentTypeError("Specify a checkpoint PATH")
    return None, Path(value).expanduser()


def registered_checkpoint(cp, family, epoch):
    """Keep the alias's inference settings and receipts when naming its exact file."""
    if epoch is None:
        return None
    for key, (group, label, roots) in RUNS.items():
        if group != family:
            continue
        for root in roots:
            for name in (f"epoch_{epoch:04d}.pt", "last.pt", "best.pt"):
                candidate = root / name
                if candidate.resolve() == cp:
                    return key, label, candidate
    return None


def add_checkpoints(result, specs, family, epoch, allow_missing=False):
    seen = {path.resolve() for _, _, path in result.values() if path is not None}
    epochs = []
    for short_label, requested in specs:
        cp = requested.resolve()
        if cp in seen:
            raise ValueError(f"Checkpoint supplied more than once: {requested}")
        seen.add(cp)
        exists = cp.is_file()
        if exists:
            try:
                actual_epoch = checkpoint_epoch(cp)
            except KeyError:
                actual_epoch = None
            if epoch is not None and actual_epoch != epoch:
                actual = f"e{actual_epoch}" if actual_epoch is not None else "no recorded epoch"
                raise ValueError(f"{requested}: expected e{epoch}, found {actual}. For mixed epochs, "
                                 "supply each column with --checkpoint and omit --epoch and presets.")
        elif allow_missing and epoch is not None and not requested.exists():
            actual_epoch = epoch
        else:
            raise FileNotFoundError(f"Checkpoint is not a readable file: {requested}")
        registered = registered_checkpoint(cp, family, actual_epoch) if exists else None
        if registered:
            key, default_label, path = registered
        else:
            key, default_label, path = None, requested.parent.name or cp.parent.name, cp
        # Multiple snapshots of the same registered run still need separate columns.
        if key is None or key in result:
            key = "active_" + signature(str(cp))
        label = short_label or default_label
        marker = f"e{actual_epoch}" if actual_epoch is not None else cp.stem
        result[key] = (family, f"{label} · {marker}", path if exists else None)
        epochs.append(actual_epoch)
    return epochs


def inference(family, config=None):
    values = dict(confidence_score="ordinal_expectation", confidence_threshold=2.,
                nms_radius=3 if family == "hsc" else 2, center_refinement="softargmax",
                center_refinement_radius=1, mask_threshold=0., stability_offset=1.,
                mask_selection="pred_iou", amp="bf16")
    if config:
        settings = json.loads(config.read_text()).get("args", {})
        if settings.get("proposal_mode") == "heatmap":
            values.update(confidence_score="heatmap",
                          confidence_threshold=float(settings.get("heatmap_threshold") or .5), nms_radius=1)
    return values


@dataclass(frozen=True)
class Case:
    entry: str
    family: str
    band: str
    arm: str
    metadata: dict
    science: Path | None
    resource: str | None

    @property
    def group(self):
        return "hsc" if self.family == "hsc" else "sky"

    @property
    def key(self):
        return f"{self.entry}/{self.band}/{self.arm}"

    @property
    def ref(self):
        return self.metadata.get("origin") or {}


def frozen_cases(catalog):
    def locate(identifier):
        data = catalog["resources"][identifier]
        return Path(catalog["roots"][data["root"]]) / data["relative"]
    for entry in catalog["experiments"]:
        if entry["kind"] != "sam":
            continue
        family = entry["id"].split("-")[1]
        for band, panels in entry["groups_data"].items():
            for arm, panel in panels["panels"].items():
                raw = panel.get("image")
                yield Case(entry["id"], family, band, arm,
                           json.loads(locate(panel["metadata"]).read_text()), locate(raw) if raw else None, raw)


@lru_cache(maxsize=64)
def coordinates(path):
    return PatchZarrReader(path)


def store_window(case, root):
    ref = case.ref
    fallback = None
    for path in frame_stores(root, case.family, ref["patch"], case.band, case.arm, ref.get("visit")):
        index_reader = coordinates(path)
        # Training tile origins are already in the parent FITS coordinate system.
        offset = (0, 0)
        if case.family == "cosmos":
            match = re.search(r"_x(\d+)_y(\d+)", path.name)
            if match and tuple(map(int, match.groups())) != (0, 0):
                offset = tuple(map(int, match.groups()))
                if not (offset[0] <= ref["x0"] < offset[0]+4096 and offset[1] <= ref["y0"] < offset[1]+4096):
                    continue
                # Older stores can carry absolute or parent-local coordinates.
                fallback = (path, exact_index(index_reader, ref["x0"], ref["y0"], offset))
        index = exact_index(index_reader, ref["x0"], ref["y0"])
        if index is not None:
            return path, index
    return fallback if fallback and fallback[1] is not None else None


def mock_window(case, original):
    target = store_window(case, NEW)
    patch = case.ref["patch"]
    if case.family == "hsc":
        source = "half_coadd" if case.arm == "coadd" else case.arm
        scene = f"hsc/{source}/patch_{patch.replace(',', '_')}/group_{case.ref.get('visit') or 0:02d}"
    elif case.family == "abell":
        scene = f"abell/{patch}"
    else:
        x, y = (case.ref[k]//4096*4096 for k in ("x0", "y0"))
        scene = f"cosmos/COSMOS_1727/{patch.removeprefix('p1727_')}_x{x:05d}_y{y:05d}"
    audit = TRAIN / "injections" / scene / f"{case.band}.json"
    stamps = audit.with_suffix(".npz")
    if not audit.is_file() or not stamps.is_file():
        return None
    record = json.loads(audit.read_text())
    ox, oy = record["native_origin"]
    x, y = case.ref["x0"] - ox, case.ref["y0"] - oy
    if not any(x-24 < row["ix"] < x+536 and y-24 < row["iy"] < y+536 for row in record["rows"]):
        return None
    raw, header = fits.getdata(case.science, header=True)
    delta = injection_delta(case, audit, header)
    if not np.any((delta != 0) & np.isfinite(raw)):
        return None
    if target and original and target[0].resolve() != original[0].resolve():
        if not np.array_equal(read_rgb(PatchZarrReader(target[0]), target[1]),
                              read_rgb(PatchZarrReader(original[0]), original[1]), equal_nan=True):
            return target, audit
    # A frozen viewer crop can fall between training tiles or outside the
    # sampled 20%. Reconstruct the same window with the archived additive stamps.
    return None, audit


def plan_cases(cases, mock):
    for case in cases:
        original = store_window(case, OLD_HSC if case.group == "hsc" else OLD_SKY) if case.science else None
        yield case, "original", original, None
        if mock and case.science:
            augmented = mock_window(case, original)
            if augmented:
                yield case, "mock", *augmented


def injection_delta(case, audit, header):
    info = json.loads(audit.read_text())
    ox, oy = info["native_origin"]
    x, y = case.ref["x0"] - ox, case.ref["y0"] - oy
    anchor = info["rows"][0]
    wx, wy = WCS(header).celestial.world_to_pixel_values(anchor["ra"], anchor["dec"])
    if not np.allclose([wx, wy], [anchor["x"]-x, anchor["y"]-y], atol=.25, rtol=0):
        raise ValueError(f"Mock WCS mismatch: {case.key}, {audit}")
    out = np.zeros((512, 512), dtype=np.float32)
    with np.load(audit.with_suffix(".npz"), allow_pickle=False) as data:
        for row, stamp in zip(info["rows"], data["models"]):
            height, width = stamp.shape
            left = row["ix"] - x - width // 2
            bottom = row["iy"] - y - height // 2
            x0, y0, x1, y1 = max(left, 0), max(bottom, 0), min(left+width, 512), min(bottom+height, 512)
            if x0 < x1 and y0 < y1:
                out[y0:y1, x0:x1] += stamp[y0-bottom:y1-bottom, x0-left:x1-left]
    if case.group == "sky":
        factor, _ = hsc_surface_brightness_factor(header)
        out *= factor
    return out


@lru_cache(maxsize=1)
def scaling_module():
    return legacy_module()


@lru_cache(maxsize=2)
def jwst_access(family):
    access = (AbellAccess(DEFAULT_ABELL_PLAN, tile_size=512) if family == "abell" else
              CosmosAccess(DEFAULT_COSMOS_ROOT, tile_size=512, lazy_browser=True, parent_cache_mb=256))
    # Both readers fill their discovery tables lazily. Publish the reader to
    # the shared cache only after those tables are complete.
    access._discover()
    return access


@lru_cache(maxsize=96)
def sky_scaling(family, band, patch, x, y):
    access = jwst_access(family)
    prepared, _ = access._prepared_window(band, patch, x, y, 4096, 4096)
    return scaling_module().fit_parent_rgb(prepared.image, clip=5., log_a=1000.)


@lru_cache(maxsize=32)
def hsc_scaling(path, band):
    with fits.open(path, memmap=True) as hdus:
        hdu = hdus[image_hdu(hdus)]
        header = hdus[0].header.copy()
        header.update(hdu.header)
        raw = hdu.data.astype(np.float32)
    prep = prepare_image(raw, header=header, source_path=Path(path),
                         config=ImagePreparationConfig(input_unit="native"))
    log_a = {"NB0387": 3000., "NB1010": 100.}.get(band, 1000.)
    return scaling_module().fit_parent_rgb(prep.image, clip=5., log_a=log_a)


def prepare(item):
    case, source, store, audit = item
    if not case.science:
        return None, None, None, None, "no_input"
    raw, header = fits.getdata(case.science, header=True)
    raw = np.asarray(raw, dtype=np.float32)
    valid = np.isfinite(raw)
    if not valid.any():
        return raw, header, None, valid, "no_coverage"
    if audit:
        delta = injection_delta(case, audit, header)
    if store:
        reader = PatchZarrReader(store[0])
        rgb = read_rgb(reader, store[1])
        if reader.has_array("band_valid_mask"):
            valid &= reader.read_first_axis("band_valid_mask", store[1]).reshape(512, 512).astype(bool)
        if audit:
            raw = raw + delta
        method = "zarr_rgb"
    else:
        ref = case.ref
        if case.group == "hsc":
            result = json.loads(case.science.with_name("result.json").read_text())
            path = result.get("source_fits")
            if not path:
                from eval.datasets.hsc_image import HscImageAccess
                from eval.datasets.base import FrameRef
                fields = FrameRef.__dataclass_fields__
                path = str(HscImageAccess(OLD_HSC, ref["tract"], grid_mode="zarr")
                           .input_fits_path(FrameRef(**{k: v for k, v in ref.items() if k in fields})))
            key = (path, case.band)
            with SCALING_LOCKS[hash(key) % len(SCALING_LOCKS)]:
                params = hsc_scaling(*key)
        else:
            x, y = (0, 0) if case.family == "abell" else tuple(
                (ref[k]+256)//4096*4096 for k in ("x0", "y0"))
            key = (case.family, case.band.lower(), ref["patch"], x, y)
            with SCALING_LOCKS[hash(key) % len(SCALING_LOCKS)]:
                params = sky_scaling(*key)
        if audit:
            raw = raw + delta
        rgb = scaling_module().apply_parent_rgb(raw, params)
        method = "reconstructed_mock_parent_rgb" if audit else "fits_legacy_parent_rgb"
    if not valid.any():
        return raw, header, None, valid, "no_coverage"
    rgb[:, ~valid] = 0
    if not np.isfinite(rgb[:, valid]).all():
        raise ValueError(f"Nonfinite RGB pixels in {case.key}/{source}")
    return raw, header, rgb, valid, method


def write_layer(path, masks):
    layer = encode(path, len(masks["selected_area"]))
    table = []
    for (row, token), bbox, start in zip(
        masks["candidate_indices"], masks["candidate_bounds"], masks["candidate_offsets"]
    ):
        table.append([int(row), int(token), *map(int, bbox), int(start)])
    layer["alternatives"] = dict(records=table, packed=b64encode(masks["candidate_packed"]).decode(),
                                 iou=masks["candidate_pred_iou"].tolist(),
                                 stability=masks["candidate_stability"].tolist(),
                                 area=masks["candidate_areas"].tolist(),
                                 selected=masks["selected_candidates"].tolist())
    return layer


def add_mask_quality(rows, masks):
    values = {field: masks[array] for field, array in MASK_QUALITY.items()}
    if any(value.shape != (len(rows),) for value in values.values()):
        raise ValueError("Selected-mask metrics do not align with the detection rows")
    for i, row in enumerate(rows):
        row.update(mask_pred_iou=json_number(values["mask_pred_iou"][i]),
                   mask_stability=json_number(values["mask_stability"][i]),
                   mask_area=int(values["mask_area"][i]))


def cached_metadata(target):
    receipt_path = target / "receipt.json"
    receipt = json.loads(receipt_path.read_text())
    meta = receipt["metadata"]
    rows = meta["catalogs"]
    if meta["status"] == "complete" and any(MASK_QUALITY.keys() - row.keys() for row in rows):
        with np.load(target / "instances.npz", allow_pickle=False) as masks:
            add_mask_quality(rows, masks)
        atomic_json(receipt_path, receipt)
    return meta


def refresh_mask_quality(product):
    panels = detections = 0
    for path in (product / "results").rglob("viewer.json"):
        viewer = json.loads(path.read_text())
        if viewer["status"] != "complete" or not viewer["catalogs"]:
            continue
        meta = cached_metadata(path.parent)
        if viewer["catalogs"] == meta["catalogs"]:
            continue
        viewer["catalogs"] = meta["catalogs"]
        atomic_json(path, viewer)
        panels += 1
        detections += len(viewer["catalogs"])
    print(f"Updated selected-mask metrics for {detections} detections in {panels} panels")


def run_frame(model, outputs, device, task, prepared):
    case, source, store, audit = task["item"]
    target = task["target"]
    target.mkdir(parents=True, exist_ok=True)
    raw, header, _, valid, method = prepared
    meta = dict(image={"shape": [512, 512]}, origin=case.ref, catalogs=[], input_source=source,
                n_detections=None, valid_fraction=float(valid.mean()) if valid is not None else None,
                status=method, scaling=method, status_label={"no_input": "无原始输入", "no_coverage": "无有效覆盖"}.get(method, "已评测"))
    if raw is not None and source == "mock":
        write_fits(target / "science.fits", raw, header)
    if outputs is not None:
        cfg = task["provenance"]["params"]
        rows = detection_rows(outputs, threshold=cfg["confidence_threshold"],
                              **{k: cfg[k] for k in ("confidence_score", "nms_radius",
                                                     "center_refinement", "center_refinement_radius")},
                              width=512, height=512, valid_mask=valid)
        masks = decode_masks(model, outputs, rows, device=device, amp=cfg["amp"],
                             threshold=cfg["mask_threshold"], valid_mask=valid, retain_candidates=True)
        if not task["checkpoint"].startswith("active_") and masks["candidate_pred_iou"].shape != (len(rows), 3):
            raise ValueError("Checkpoint did not produce three mask candidates")
        mask_path = target / "instances.npz"
        np.savez_compressed(mask_path, **masks)
        atomic_json(target / "instances.json", write_layer(mask_path, masks))
        maps = confidence_maps(outputs, width=512, height=512, valid_mask=valid, score_mode=cfg["confidence_score"])
        write_fits(target / "confidence.fits", maps["score"], header)
        write_fits(target / "mask_union.fits", mask_union(masks), header)
        meta["catalogs"] = [
            {**{k: json_number(v) for k, v in row.items()}, "X_IMAGE": float(row["x"])+1,
             "Y_IMAGE": float(row["y"])+1, "sam_detection": True, "detection_id": i+1}
            for i, row in enumerate(rows)]
        add_mask_quality(meta["catalogs"], masks)
        meta["n_detections"] = len(rows)
        meta["status"] = "complete"
    atomic_json(target / "receipt.json", {"provenance": task["provenance"], "metadata": meta})


def ready(task):
    target = task["target"]
    try:
        rec = json.loads((target / "receipt.json").read_text())
        if rec["provenance"] != task["provenance"]:
            return False
        required = []
        if rec["metadata"]["status"] == "complete":
            required.extend(("confidence.fits", "mask_union.fits", "instances.npz", "instances.json"))
        if task["item"][1] == "mock" and rec["metadata"]["status"] != "missing_checkpoint":
            required.append("science.fits")
        return all((target / name).is_file() and (target / name).stat().st_size for name in required)
    except (OSError, ValueError, KeyError):
        return False


def publish(base, tasks, checkpoint_map, product, *, epoch=21, comparisons_only=False,
            pending_targets=frozenset()):
    from astro_viewer.catalog import Catalog
    doc = deepcopy(base)
    if comparisons_only:
        # Only the selected science frames are inputs from the frozen catalog.
        images = {task["item"][0].resource for task in tasks} - {None}
        doc["resources"] = {key: base["resources"][key] for key in images}
        roots = {item["root"] for item in doc["resources"].values()}
        doc["roots"] = {key: base["roots"][key] for key in roots}
        doc["raw_roots"] = []
    doc["roots"]["sam_comparison"] = str(product)
    catalog = Catalog(doc)
    entries = {}
    def resource(path, **kwargs):
        return catalog.add("sam_comparison", path.relative_to(product), **kwargs)
    original = {e["id"]: e for e in base["experiments"]}
    heading = f"Epoch {epoch} checkpoint 对比" if epoch is not None else "Checkpoint 对比"
    for task in tasks:
        case, source, _, _ = task["item"]
        key = task["checkpoint"]
        family, label, cp = checkpoint_map[key]
        entry = entries.get(case.entry)
        if entry is None:
            entry = deepcopy(original[case.entry])
            entry.update(id="compare-" + case.entry, experiment_id="compare-" + entry["experiment_id"],
                         sam_group_title=entry["sam_group_title"] + " · " + heading,
                         sam_config={"label": heading, "comparison": True, "group": family},
                         models={}, groups_data={b: {"panels": {}} for b in entry["bands"]})
            entries[case.entry] = entry
        arm = f"{key}-{case.arm}-{source}"
        variant = {"noisy": "Noisy · group 00", "coadd": "Half coadd", "sam": "原观测"}[case.arm]
        entry["models"][arm] = f"{label} · {variant}" + (" + mock" if source == "mock" else "")
        target = task["target"]
        pending = target in pending_targets
        if pending:
            meta = dict(image={"shape": [512, 512]}, origin=case.ref, catalogs=[],
                        status="pending", status_label="等待评测", input_source=source)
        else:
            meta = cached_metadata(target)
        meta.update(checkpoint=str(cp) if cp else None, inference_parameters=task["provenance"]["params"])
        panel = dict(model=arm, k=1, image=case.resource, run_key=key, run_label=label,
                     input_variant=case.arm, input_source=source)
        if source == "mock" and cp and not pending:
            panel["image"] = resource(target / "science.fits", format="fits")
        elif source == "mock" and pending:
            panel["image"] = None
        if meta["status"] == "complete":
            meta["mask_instances"] = resource(target / "instances.npz")
            meta["mask_layer_resource"] = resource(target / "instances.json")
            meta["confidence_resource"] = resource(target / "confidence.fits", format="fits")
            panel["segmentation"] = resource(target / "mask_union.fits", format="fits")
        metadata = target / ("viewer.pending.json" if pending else "viewer.json")
        if not metadata.exists() or json.loads(metadata.read_text()) != meta:
            atomic_json(metadata, meta)
        panel["metadata"] = resource(metadata)
        entry["groups_data"][case.band]["panels"][arm] = panel
    def by_input(key):
        _, arm, source = key.rsplit("-", 2)
        return source != "original", arm
    for entry in entries.values():
        entry["bands"] = [b for b in entry["bands"] if entry["groups_data"][b]["panels"]]
        entry["groups"] = list(entry["bands"])
        entry["groups_data"] = {b: entry["groups_data"][b] for b in entry["bands"]}
        entry["models"] = dict(sorted(entry["models"].items(), key=lambda item: by_input(item[0])))
        for band in entry["groups_data"].values():
            band["panels"] = dict(sorted(band["panels"].items(), key=lambda item: by_input(item[0])))
    doc["experiments"] = list(entries.values()) if comparisons_only else [*entries.values(), *base["experiments"]]
    doc["default_experiment"] = "compare-" + base["default_experiment"] if base["default_experiment"] in entries else next(iter(doc["experiments"]))["id"]
    catalog_key = signature(dict(targets=[str(t["target"]) for t in tasks], heading=heading,
                                 labels=[(key, label) for key, (_, label, _) in checkpoint_map.items()],
                                 comparisons_only=comparisons_only, scoped_catalog_version=2,
                                 pending=sorted(str(path) for path in pending_targets)))
    catalog_path = product / "catalogs" / (catalog_key + ".json")
    atomic_json(catalog_path, doc)
    return catalog_path


def build_tasks(rows, checkpoint_map, product):
    tasks = []
    for name, (family, label, checkpoint) in checkpoint_map.items():
        identity = checkpoint_identity(checkpoint) if checkpoint else None
        config_path = checkpoint.with_name("run_config.json") if checkpoint else None
        config = file_identity(config_path) if config_path else None
        params = inference(family, config_path if name.startswith("active_") else None)
        for item in rows:
            case, source, store, audit = item
            if case.group != family:
                continue
            provenance = dict(version=VERSION, model=identity, config=config, params=params,
                              case=case.key, window={k: case.ref.get(k) for k in ("x0","y0","x1","y1")},
                              input=source, science=file_identity(case.science) if case.science else None,
                              store=[file_identity(store[0]), store[1]] if store else None,
                              audit=[file_identity(audit), file_identity(audit.with_suffix(".npz"))] if audit else None)
            if checkpoint is None:
                provenance["missing_checkpoint"] = label
            target = product / "results" / name / case.key / source / signature(provenance)
            tasks.append(dict(checkpoint=name, item=item, target=target, provenance=provenance))
    return tasks


def evaluate(tasks, checkpoint_map, batch_size, update):
    cached = sum(ready(task) for task in tasks)
    completed = cached
    device = torch.device("cuda:0")
    def report(stage, name="", actual=None):
        update(dict(stage=stage, experiment=name, completed=completed, cached=cached, total=len(tasks), batch_size=actual))
    pending = [t for t in tasks if not ready(t)]
    report("checking_cache")
    for task in pending:
        missing = task["provenance"].get("missing_checkpoint")
        if missing:
            case, source, _, _ = task["item"]
            atomic_json(task["target"] / "receipt.json", {"provenance": task["provenance"], "metadata": {
                "image": {"shape": [512, 512]}, "origin": case.ref, "catalogs": [], "input_source": source,
                "status": "missing_checkpoint", "status_label": "未评测 · 缺少 checkpoint",
                "reason": f"{missing} 尚无可用权重。此栏仅显示原图，不代表零检出。",
            }})
            completed += 1
    pending = [t for t in pending if not t["provenance"].get("missing_checkpoint")]
    if pending and not torch.cuda.is_available():
        raise RuntimeError("未发现可见 GPU。请在可访问 NVIDIA 驱动的主机运行，并用 CUDA_VISIBLE_DEVICES 选择空闲 GPU。")
    for key, (_, _, checkpoint) in checkpoint_map.items():
        subset = [t for t in pending if t["checkpoint"] == key]
        if not subset:
            continue
        report("loading_model", key)
        if checkpoint_identity(checkpoint) != subset[0]["provenance"]["model"]:
            raise RuntimeError(f"Checkpoint changed since planning: {checkpoint}; use a frozen epoch file")
        model, cfg = load_cellect_model(checkpoint, None, device, [subset[0]["item"][0].band])
        if checkpoint_identity(checkpoint) != subset[0]["provenance"]["model"]:
            raise RuntimeError(f"Checkpoint changed while loading: {checkpoint}; use a frozen epoch file")
        model._browser_mask_config = cfg
        size = batch_size
        i = 0
        with ThreadPoolExecutor(max_workers=4) as cpu:
            while i < len(subset):
                batch = subset[i:i+size]
                report("preparing_inputs", key, size)
                prepared = list(cpu.map(prepare, (t["item"] for t in batch)))
                active = {idx: value[2] for idx, value in enumerate(prepared) if value[2] is not None}
                report("inference", key, size)
                try:
                    outputs = infer_cellect(model=model, image_tensor=torch.from_numpy(np.stack(list(active.values()))[:, None]),
                                            device=device, amp="bf16") if active else {}
                except torch.cuda.OutOfMemoryError:
                    if size <= 8:
                        raise
                    size //= 2
                else:
                    report("decoding_masks", key, size)
                    indices = {idx: j for j, idx in enumerate(active)}
                    for idx, (task, values) in enumerate(zip(batch, prepared)):
                        try:
                            band_out = (select_band_outputs({k: v[indices[idx]:indices[idx]+1]
                                        for k, v in outputs.items() if torch.is_tensor(v)}, 0) if idx in active else None)
                            run_frame(model, band_out, device, task, values)
                        except torch.cuda.OutOfMemoryError:
                            if size <= 8:
                                raise
                            size //= 2
                            break
                        completed += 1
                        i += 1
                        report("decoding_masks", key, size)
                    del outputs, band_out
                    if i == len(subset) or size == len(batch):
                        continue
                torch.cuda.empty_cache()
        del model
        torch.cuda.empty_cache()
    report("publishing")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selections = parser.add_mutually_exclusive_group()
    selections.add_argument("--experiments", nargs="*", choices=tuple(CHECKPOINTS), help="Legacy epoch-21 presets")
    selections.add_argument("--runs", nargs="+", choices=tuple(RUNS), help="Run aliases, displayed in argument order")
    parser.add_argument("--epoch", type=int,
                        help="Require the same completed epoch (1-based) for every column. For mixed epochs, "
                             "omit this option and supply each model with --checkpoint. Run presets default to 21.")
    parser.add_argument("--allow-missing-epoch", action="store_true", help="Show unavailable weights as an unscored panel")
    parser.add_argument("--tile", action="append", help="Repeat an exact tile ID from --list-tiles")
    parser.add_argument("--band", action="append", help="Repeat a filter such as F115W")
    parser.add_argument("--base-catalog", type=Path, default=OUT / "viewer_catalog.json")
    parser.add_argument("--list-tiles", action="store_true", help="List the catalogued tile IDs and filters; no inference")
    parser.add_argument("--checkpoint", action="append", type=checkpoint_spec, default=[], metavar="[LABEL=]PATH",
                        help="Add a local checkpoint in column order. Repeat for multiple panels; optional LABEL is displayed instead of the run name.")
    parser.add_argument("--family", choices=("sky", "hsc"), help="Dataset family for checkpoints supplied by path")
    parser.add_argument("--mock", action="store_true")
    parser.add_argument("--batch", type=int, choices=(8, 16, 32), default=32)
    parser.add_argument("--status-file", type=Path)
    parser.add_argument("--product", type=Path, default=PRODUCT)
    parser.add_argument("--inventory", action="store_true")
    parser.add_argument("--refresh-mask-quality", action="store_true",
                        help="Fill hover metrics for published panels from saved instance NPZ files")
    args = parser.parse_args()
    product = args.product.resolve()
    if args.refresh_mask_quality:
        refresh_mask_quality(product)
        return
    base = json.loads(args.base_catalog.read_text())
    if args.list_tiles:
        for item in base["experiments"]:
            if item.get("kind") == "sam":
                print(item["id"], ", ".join(item.get("bands", [])), sep="\t")
        return
    if args.epoch is not None and args.epoch < 1:
        parser.error("--epoch must be positive")
    if bool(args.checkpoint) != bool(args.family):
        parser.error("--checkpoint and --family must be specified together")
    experiments = args.experiments
    if experiments is None:
        experiments = [] if args.checkpoint or args.runs else list(CHECKPOINTS)
    if not (args.runs or experiments or args.checkpoint):
        parser.error("Select at least one checkpoint")
    if experiments and args.epoch not in (None, 21):
        parser.error("--experiments selects fixed e21 snapshots; use --runs or --checkpoint for a different epoch")
    preset_epoch = (args.epoch or 21) if args.runs or experiments else None
    expected_epoch = preset_epoch if preset_epoch is not None else args.epoch
    status = {}
    def update(event):
        status.update(event)
        if args.status_file and not args.inventory:
            atomic_json(args.status_file, status)
        if not args.status_file or event.get("stage") in ("ready", "failed"):
            print(json.dumps(status, ensure_ascii=False), flush=True)
    try:
        update(dict(stage="planning", completed=0, total=None, cached=0))
        names = (select_runs(args.runs, preset_epoch, args.allow_missing_epoch) if args.runs
                 else {key: CHECKPOINTS[key] for key in experiments})
        epochs = add_checkpoints(names, args.checkpoint, args.family, expected_epoch, args.allow_missing_epoch)
        common_epoch = expected_epoch if expected_epoch is not None else epochs[0] if len(set(epochs)) == 1 else None
        wanted_tiles = set(args.tile or [])
        wanted_bands = {b.upper() for b in args.band or []}
        families = {family for family, _, _ in names.values()}
        cases = [c for c in frozen_cases(base) if c.group in families
                 and (not wanted_tiles or c.entry in wanted_tiles)
                 and (not wanted_bands or c.band.upper() in wanted_bands)]
        if not cases or wanted_tiles - {c.entry for c in cases} or wanted_bands - {c.band.upper() for c in cases}:
            raise ValueError("No matching evaluated tile/band for part of the selection; see --list-tiles")
        rows = list(plan_cases(cases, args.mock))
        tasks = build_tasks(rows, names, product)
        if args.inventory:
            from collections import Counter
            counts = Counter((c.family, s, "exact_zarr" if z else "fits" if c.science else "missing")
                             for c, s, z, _ in rows)
            print(json.dumps({"cases": {"/".join(k): v for k, v in sorted(counts.items())}, "jobs": len(tasks),
                              "columns": [{"label": label, "checkpoint": str(path) if path else None}
                                          for _, label, path in names.values()]}, ensure_ascii=False))
            return
        product.mkdir(parents=True, exist_ok=True)
        with (product / "cuda0.lock").open("a") as lock:
            update(dict(stage="waiting", total=len(tasks)))
            fcntl.flock(lock, fcntl.LOCK_EX)
            evaluate(tasks, names, args.batch, update)
            catalog = publish(base, tasks, names, product, epoch=common_epoch,
                              comparisons_only=bool(args.runs or args.checkpoint))
        update(dict(stage="ready", catalog=catalog.stem, catalog_path=str(catalog)))
    except Exception as exc:
        update(dict(stage="failed", error=str(exc)))
        raise


if __name__ == "__main__":
    main()
