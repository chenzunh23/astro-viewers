"""Versioned long-demo comparison baseline, independent of model predictions."""

import numpy as np
import warnings

POLICY = "asteris_long_demo_coadd_v1"


def baseline_policy(frames):
    return dict(
        policy=POLICY,
        raw_frames=int(frames),
        network_frames=min(int(frames), 8),
        order="valid mean to eight if K>8; global 3-sigma clip; mean; median residual restore",
        statistics_precision="float32",
        clip_sigma=3,
        normalization_scale=4,
        residual="official filter_zero_pixels then temporal median",
    )


def long_demo_coadd(raw, valid):
    from .inference import prepare_raw

    raw = np.asarray(raw, dtype=np.float64)
    valid = np.asarray(valid, dtype=bool) & np.isfinite(raw)
    if raw.shape != valid.shape or raw.ndim != 3:
        raise ValueError("Long-demo baseline requires matching native frames and validity")
    if len(raw) > 8:
        if len(raw) % 8:
            raise ValueError("Long-demo baseline requires equal groups into eight frames")
        blocks = raw.reshape(8, len(raw) // 8, *raw.shape[1:])
        support = valid.reshape(blocks.shape)
        count = support.sum(1)
        raw = np.divide(
            np.where(support, blocks, 0).sum(1),
            count,
            out=np.zeros_like(blocks[:, 0]),
            where=count > 0,
        )
        valid = count > 0
    raw = np.where(valid, raw, 0).astype(np.float32)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Mean of empty slice", category=RuntimeWarning)
        warnings.filterwarnings(
            "ignore", message="All-NaN slice encountered", category=RuntimeWarning
        )
        prepared = prepare_raw(raw, input_valid=valid, statistics_dtype=np.float32)
        # The pinned demo uses zero sentinels both before stack centering and in
        # its final mean. Replay these stages, including rare valid cancellation
        # zeros, rather than silently mixing explicit-mask and official products.
        saved = np.where(prepared.saved != 0, prepared.saved, np.nan)
        bias = np.nanmedian(np.nanmean(saved, axis=0))
        centered = np.nan_to_num(saved - bias, nan=0)
        supported = centered != 0
        patch = np.where(supported, centered, np.nan)
        patch_bias = np.nanmedian(np.nanmedian(patch, axis=0))
        network = np.nan_to_num(patch - patch_bias, nan=0)
        reconstructed = (network + patch_bias) + bias
        mean = np.nanmean(np.where(supported, 1.0, np.nan) * reconstructed, axis=0)
        result = (
            (mean - 1) * 4 * np.float32(prepared.std)
            + np.float32(prepared.median)
            + prepared.residual
        )
    return np.where(supported.any(0), result, 0).astype("f4")
