"""Materialize selected historical SAM products for Astro Viewer."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import faulthandler
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess
import sys
import types

import numpy as np
import torch
from astropy.io import fits
from astropy.stats import sigma_clipped_stats
from astropy.wcs import WCS

OUT = Path(os.environ.get('ASTRO_VIEWER_BUNDLE', '/home/czh23/analysis/2026-12/2026-12-05/astro_viewer_sam')).expanduser()
REPO = Path(os.environ.get('CELLECT_ROOT', Path(__file__).resolve().parents[3])).expanduser()
sys.path.insert(0, str(REPO))
from eval.datasets.base import FrameRef
from eval.datasets.jwst_fields import AbellAccess, CosmosAccess, DEFAULT_ABELL_PLAN, DEFAULT_COSMOS_ROOT, window_header
from eval.eval_utils import detection_rows, infer_cellect, load_cellect_model, select_band_outputs
from eval.hsctiles.browser_confidence import confidence_maps
from eval.hsctiles.browser_masks import decode_masks
from preprocessing.dataset_inputs import image_hdu
from preprocessing.utils import nan_boundaries

HSC = "hsc_new_mask1110e21_20261111_151852"
SKY = "abell_blue1110e21_20261110_132715"
LEGACY_SCALING = "2ec3d6b"
SKY_FIELDS = {
    "x+00_y+00": [(0, 0), (1, 2), (3, 2), (5, 6)],
    "x+01_y+00": [(1, 4), (2, 5), (4, 4), (3, 5), (4, 5)],
    "x+00_y-01": [(0, 5), (2, 7)],
    "p1727_P0019": [(0, 0), (4, 34), (22, 34), (27, 38), (30, 38)],
}
HSC_FIELDS = {"4,5": [(1, 7), (1, 9), (6, 4), (4, 9), (7, 10)],
              "6,1": [(0, 6), (0, 7), (8, 8)]}


def write_json(path, obj):
    temp = path.with_suffix(".partial")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temp.replace(path)


def json_number(x):
    y = float(x)
    return y if np.isfinite(y) else None


def exports(name):
    root = REPO / "eval/hsctiles/interactive_selected" / name
    records = {row["candidate_id"]: row for line in (root/"export_manifest.jsonl").read_text().splitlines()
               if line.strip() for row in [json.loads(line)]}
    # The browser rewrites the manifest on each selection export. Per-frame
    # receipts from earlier exports are still authoritative.
    for path in root.glob("*/*/*/*/*.json"):
        row = json.loads(path.read_text())
        if {"candidate_id", "inference_parameters", "checkpoint", "detect_csv_path"} <= row.keys():
            records[row["candidate_id"]] = row
    return list(records.values())


def saved_model(name):
    source = exports(name)
    checkpoint, inference = source[0]["checkpoint"], source[0]["inference_parameters"]
    assert all(item["checkpoint"] == checkpoint and item["inference_parameters"] == inference for item in source)
    return Path(checkpoint), inference, source


def legacy_module():
    import legacy_parent_scaling
    return legacy_parent_scaling


@lru_cache(maxsize=128)
def sample_original_background(path, size, mtime_ns):
    """Same sampled pixels/statistics as the server, without scalar FITS seeks."""
    with fits.open(path, memmap=False) as hdus:
        image = hdus[image_hdu(hdus)]
        ny, nx = image.shape
        sy, sx = max(1, (ny+511)//512), max(1, (nx+511)//512)
        sample = np.asarray([image.section[y, :][::sx] for y in range(0,ny,sy)],dtype=np.float64)
    values = sample[np.isfinite(sample)]
    if not values.size:
        return None
    _,center,sigma=sigma_clipped_stats(values,sigma=3.,maxiters=None)
    center=float(center) if np.isfinite(center) else float(np.median(values))
    sigma=float(sigma) if np.isfinite(sigma) and sigma>0 else float(np.std(values))
    return center,sigma if np.isfinite(sigma) and sigma>0 else 1.


def sky_tasks():
    abell = AbellAccess(DEFAULT_ABELL_PLAN, tile_size=512)
    cosmos = CosmosAccess(DEFAULT_COSMOS_ROOT, tile_size=512, lazy_browser=True, parent_cache_mb=640)
    for patch, tiles in SKY_FIELDS.items():
        access = cosmos if patch.startswith("p1727") else abell
        bands = sorted(access._discover()[patch], key=lambda b: (b not in ("f115w", "f444w"), b))
        for band in bands:
            grid = access.grid_header(band, patch)
            nx, ny = grid["NAXIS1"], grid["NAXIS2"]
            for tx, ty in tiles:
                tile = f"x{tx:03d}_y{ty:03d}"
                x, y = tx * 512, ty * 512
                if x >= nx or y >= ny:
                    raise ValueError(f"Requested tile outside coordinate grid: {patch}/{band}/{tile}")
                ref = FrameRef(f"{patch}/{band}/{tile}", str(access.root), "default", patch, band.upper(),
                    str(access.image_file(band, patch)), ty*((nx+511)//512)+tx, tile,
                    x, y, x+512, y+512, 0, 0, 0, 1, None, None, None, access.dataset)
                yield access, ref, window_header(grid, x, y, 512, 512)


def result_path(ref):
    return OUT / "cases" / ref.dataset.replace(":", "_") / ref.patch / ref.tile_id / ref.band / "result.json"


def write_fits(path, plane, header):
    hdu = fits.PrimaryHDU(np.asarray(plane), header=header)
    hdu.writeto(path, overwrite=True)


def mask_union(masks):
    union = np.zeros((int(masks["height"]), int(masks["width"])), dtype=np.int16)
    for i, (x0,y0,x1,y1) in enumerate(masks["bounds"]):
        bits = masks["packed"][masks["offsets"][i]:masks["offsets"][i+1]]
        roi = np.unpackbits(bits, count=(y1-y0+1)*(x1-x0+1)).reshape(y1-y0+1,x1-x0+1).astype(bool)
        union[y0:y1+1, x0:x1+1] |= roi
    return union


def record_saved(ref, header, old, checkpoint, inference):
    path = result_path(ref)
    path.parent.mkdir(parents=True, exist_ok=True)
    with np.load(old["npz_path"]) as data:
        science = data["image"]
    write_fits(path.parent / "science.fits", science, header)
    rows = []
    with open(old["detect_csv_path"], newline="") as f:
        for row in csv.DictReader(f):
            rows.append({k: json_number(v) for k,v in row.items() if v is not None and v != ""})
    if len(rows) != old["n_detections"]:
        raise ValueError(f"Detection count mismatch: {old['detect_csv_path']}")
    npz = Path(old["confidence_npz_path"])
    if npz.is_file():
        with np.load(npz) as c:
            write_fits(path.parent / "confidence.fits", c["score"].astype(np.float32), header)
    mpng = Path(old["mask_png_path"])
    packed = Path(old.get("mask_npz_path") or str(Path(old["npz_path"]).with_name(Path(old["npz_path"]).stem+"_masks.npz")))
    if packed.is_file():
        with np.load(packed) as masks:
            write_fits(path.parent / "mask_union.fits", mask_union(masks), header)
    write_json(path, dict(ref=ref.to_dict(), status="reused", checkpoint=str(checkpoint),
        inference_parameters=inference, rows=rows, mask_png=str(mpng) if mpng.is_file() else None,
        mask_instances=str(packed) if packed.is_file() else None, original_export=old["npz_path"]))


def run_sky(args):
    nan_boundaries._sampled_background = sample_original_background
    checkpoint, inference, saved = saved_model(SKY)
    original = {(r["patch"], r["tile_id"], r["band"]):r for r in saved}
    legacy = legacy_module()
    device = torch.device(args.device)
    model, cfg = load_cellect_model(checkpoint, None, device, ["F115W"], dynamic_image_size=True)
    assert model.decoder.proposal_mode == "ordinal"
    model._browser_mask_config = cfg

    @lru_cache(maxsize=180)
    def stats(access, band, patch, px, py):
        print(f"scaling parent {access.dataset}/{patch}/{band} {px},{py}",flush=True)
        prepared, _ = access._prepared_window(band, patch, px, py, 4096, 4096)
        if not prepared.input_valid_mask.any():
            return None
        return legacy.fit_parent_rgb(prepared.image, clip=inference["clip_threshold"],
            log_a=inference["log_a"], high_percentile=inference["log_high_percentile"],
            q=inference["lupton_q"], stretch=inference["lupton_stretch"])

    def crop(task):
        access, ref, header = task
        prep, _ = access._prepared_window(ref.band, ref.patch, ref.x0, ref.y0, 512, 512)
        if not prep.input_valid_mask.any():
            return prep, None
        px = ((ref.x0+256)//4096)*4096 if ref.dataset == "jwst_cosmos" else 0
        py = ((ref.y0+256)//4096)*4096 if ref.dataset == "jwst_cosmos" else 0
        return prep, (access, ref.band, ref.patch, px, py)

    def prepare_group(pool, tasks):
        crops = list(pool.map(crop, tasks))
        keys = list(dict.fromkeys(key for _, key in crops if key is not None))
        params_by_parent = dict(zip(keys, pool.map(lambda key: stats(*key), keys)))
        def scale(item):
            prep, key = item
            if key is None:
                return prep, None
            params = params_by_parent[key]
            if params is None:
                raise ValueError(f"Valid science on invalid scaling parent: {key[1:]}")
            rgb = legacy.apply_parent_rgb(prep.image, params)
            rgb[:,~prep.input_valid_mask] = 0.
            return prep, rgb
        return list(pool.map(scale, crops))

    tasks = list(sky_tasks())
    pending = []
    for access, ref, header in tasks:
        path = result_path(ref)
        saved_row = original.get((ref.patch, ref.tile_id, ref.band))
        if saved_row is not None:
            if path.is_file() and json.loads(path.read_text())["status"] == "reused":
                continue
            assert (saved_row["x0"],saved_row["y0"],saved_row["x1"],saved_row["y1"]) == (ref.x0,ref.y0,ref.x1,ref.y1)
            record_saved(ref, header, saved_row, checkpoint, inference)
            print(f"reused {ref.token}", flush=True)
        elif not path.is_file():
            pending.append((access,ref,header))
    print(f"sky total={len(tasks)} pending={len(pending)}", flush=True)
    # Fit different parents in parallel, exactly once per statistics key.
    # Keep the original maximum GPU batch size independent of this CPU grouping.
    with ThreadPoolExecutor(max_workers=args.workers) as pool, ThreadPoolExecutor(max_workers=1) as prefetch:
        group_size = args.batch * 3
        groups = [pending[i:i+group_size] for i in range(0, len(pending), group_size)]
        future = prefetch.submit(prepare_group, pool, groups[0]) if groups else None
        for group_index, tasks in enumerate(groups):
            prepared_group = future.result()
            if group_index + 1 < len(groups):
                future = prefetch.submit(prepare_group, pool, groups[group_index + 1])
            for start in range(0,len(tasks),args.batch):
                batch = tasks[start:start+args.batch]
                prepared = prepared_group[start:start+args.batch]
                write_sky_batch(model, device, inference, batch, prepared, checkpoint)


def write_sky_batch(model, device, inference, batch, prepared, checkpoint):
    nonempty = [i for i,(_, rgb) in enumerate(prepared) if rgb is not None]
    if nonempty:
        inp = torch.from_numpy(np.stack([prepared[i][1] for i in nonempty])[:,None])
        outputs = infer_cellect(model=model, image_tensor=inp, device=device, amp=inference["amp"])
        select = {j:i for i,j in enumerate(nonempty)}
    for i, (_,ref,header) in enumerate(batch):
        path = result_path(ref)
        path.parent.mkdir(parents=True,exist_ok=True)
        prep,rgb = prepared[i]
        write_fits(path.parent/"science.fits",prep.image,header)
        item = dict(ref=ref.to_dict(), checkpoint=str(checkpoint), inference_parameters=inference,
            scaling_revision=LEGACY_SCALING, valid_fraction=float(prep.input_valid_mask.mean()), rows=[])
        if rgb is None:
            item.update(status="no_coverage", reason="No observed pixels in this band/tile")
        else:
            j=select[i]
            band_out=select_band_outputs({k:v[j:j+1] for k,v in outputs.items() if torch.is_tensor(v)},0)
            coverage=np.isfinite(prep.image)
            rows=detection_rows(band_out, threshold=inference["confidence_threshold"],
                nms_radius=inference["nms_radius"],confidence_score=inference["confidence_score"],
                center_refinement=inference["center_refinement"],
                center_refinement_radius=inference["center_refinement_radius"],
                width=512,height=512,valid_mask=coverage)
            masks=decode_masks(model,band_out,rows,device=device,amp=inference["amp"],
                threshold=inference["mask_threshold"], box_scale=inference["mask_box_scale"],
                valid_mask=prep.input_valid_mask, selection=inference["mask_selection"],chunk_size=32)
            for row,iou,stability,area in zip(rows,masks["selected_pred_iou"],masks["stability_score"],masks["selected_area"]):
                row.update(mask_pred_iou=float(iou),mask_stability=float(stability),mask_area=int(area))
            maps=confidence_maps(band_out,width=512,height=512,valid_mask=coverage,score_mode=inference["confidence_score"])
            write_fits(path.parent/"confidence.fits",maps["score"],header)
            write_fits(path.parent/"mask_union.fits",mask_union(masks),header)
            mask_path=path.parent/"instances.npz"
            np.savez_compressed(mask_path,**masks)
            np.savez_compressed(path.parent/"confidence.npz",**maps)
            item.update(status="new_inference",rows=[{k:json_number(v) for k,v in row.items()} for row in rows],
                        mask_instances=str(mask_path))
        write_json(path,item)
        print(f'{item["status"]} {ref.token} detections={len(item["rows"])} coverage={item["valid_fraction"]:.3f}',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device",default="cuda")
    parser.add_argument("--workers",type=int,default=5)
    parser.add_argument("--batch",type=int,default=8)
    faulthandler.dump_traceback_later(75, repeat=True)
    run_sky(parser.parse_args())


if __name__ == "__main__":
    main()
