"""Aperture-noise references tied to frozen HSC coadd inputs and preprocessing."""

import numpy as np
from astropy.stats import sigma_clip
from scipy.ndimage import binary_dilation

from astro_viewer.catalog import digest, file_hash, read_json


def calibration_key(source_identity, preprocessing):
    return digest(dict(source_identity=source_identity, preprocessing=preprocessing))


def coadd_preprocessing(preprocessing):
    # predict_hsc computes this baseline directly from raw frames with two
    # clipping passes. restore_clip only affects the network's restored output.
    return {k: v for k, v in (preprocessing or {}).items() if k != "restore_clip"}


def reference_for(config, source, groups):
    from astro_viewer.registry.identity import metadata

    meta = metadata(source)
    baseline = meta.get("coadd_baseline")
    if (
        not isinstance(baseline, dict)
        or baseline.get("policy") != "hsc_two_pass_sigma_clipped_weighted_coadd_v1"
    ):
        return []
    key = calibration_key(meta.get("source_identity"), meta.get("inference_preprocessing"))
    record = config.get("hsc_aperture_references", {}).get(key)
    if not record:
        matches = [
            item
            for item in config.get("hsc_aperture_references", {}).values()
            if item["source_identity"] == meta.get("source_identity")
            and coadd_preprocessing(item["preprocessing"])
            == coadd_preprocessing(meta.get("inference_preprocessing"))
            and item["reference"]["groups"] == groups
        ]
        if len(matches) > 1:
            raise ValueError("Ambiguous HSC coadd noise calibrations")
        record = matches[0] if matches else None
    if not record or record["reference"]["groups"] != groups:
        return []
    return [record["reference"]]


def install_reference(registry, path):
    """Enrich matching coadds only; keep curve/metric/image/result identities fixed."""
    record = read_json(path)
    if record["key"] != calibration_key(record["source_identity"], record["preprocessing"]):
        raise ValueError("HSC noise calibration identity mismatch")
    ref = record["reference"]
    if ref["aperture_radius_pixels"] != 5 or ref["annulus"] != [10, 15] or ref["zeropoint"] != 27:
        raise ValueError("HSC reference does not match r5 science photometry")
    if ref["groups"] <= 0 or ref["sigma_aperture"] <= 0:
        raise ValueError("Invalid HSC reference population/noise")
    for nsigma in (3, 5):
        np.testing.assert_allclose(
            ref[f"depth{nsigma}"], 27 - 2.5 * np.log10(nsigma * ref["sigma_aperture"])
        )
    record["reference"] = dict(
        ref, calibration_artifact=str(path), calibration_sha256=file_hash(path)
    )
    changed = []
    with registry.lock, registry.store.db:
        registry.config.setdefault("hsc_aperture_references", {})[record["key"]] = record
        for row in registry.store.all("results"):
            if row["model_id"] != "coadd":
                continue
            references = reference_for(registry.config, row["source"], row["groups"])
            if references and row["aperture_depths"] != references:
                row["aperture_depths"] = references
                registry.store.put("results", row)
                changed.append(row["id"])
        registry.store.set_meta("config", registry.config)
        registry.store.bump()
    return dict(key=record["key"], updated_results=changed, reference=record["reference"])


def blank_aperture_noise(image, source_mask, truth_xy, *, seed, samples=1000):
    """Use the science r5/annulus10:15 measurement on masked blank positions."""
    from mock_test_pipeline.hsc_sep import aperture_flux

    image = np.asarray(image, dtype=np.float32)
    yy, xx = np.indices(image.shape)
    occupied = np.asarray(source_mask, dtype=bool) | ~np.isfinite(image)
    for x, y in truth_xy:
        occupied |= (xx - x) ** 2 + (yy - y) ** 2 <= 8**2
    # Keep the core aperture away from source masks; robust annulus subtraction
    # uses exactly the existing evaluator, including its pixel-center convention.
    blank = ~binary_dilation(occupied, iterations=6)
    blank[:16] = blank[-16:] = False
    blank[:, :16] = blank[:, -16:] = False
    candidates = np.flatnonzero(blank)
    if len(candidates) < 128:
        raise ValueError(f"Insufficient HSC blank positions: {len(candidates)}")
    rng = np.random.default_rng(seed)
    chosen = rng.choice(candidates, min(samples, len(candidates)), replace=False)
    y, x = np.unravel_index(chosen, image.shape)
    positions = np.column_stack((x, y)) + rng.uniform(-0.5, 0.5, (len(chosen), 2))
    flux, valid = aperture_flux(image, positions, radius=5, annulus=(10, 15))
    clipped = sigma_clip(flux[valid & np.isfinite(flux)], sigma=3, maxiters=5).compressed()
    sigma = float(np.std(clipped))
    if len(clipped) < 128 or not np.isfinite(sigma) or sigma <= 0:
        raise ValueError("Invalid HSC blank-aperture noise")
    return dict(sigma_aperture=sigma, samples=len(chosen), retained=len(clipped))


def depth_reference(rows):
    sigmas = np.array([r["sigma_aperture"] for r in rows])
    sigma = float(np.mean(sigma_clip(sigmas, sigma=3, maxiters=5).compressed()))
    return dict(
        k=8,
        model="coadd",
        key="k8_coadd",
        depth3=float(27 - 2.5 * np.log10(3 * sigma)),
        depth5=float(27 - 2.5 * np.log10(5 * sigma)),
        sigma_aperture=sigma,
        zeropoint=27,
        aperture_radius_pixels=5,
        annulus=[10, 15],
        groups=len(rows),
        blank_apertures=sum(r["samples"] for r in rows),
        definition="r5 center aperture; Background2D 32/3 + clipped annulus 10:15; "
        "masked blank apertures, 3-sigma-clipped std per group, clipped mean across groups",
    )
