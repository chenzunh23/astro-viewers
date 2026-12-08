"""Shared frozen-curve and preview linkage contracts used by exporters and registry."""

import numpy as np


def require(condition, message):
    if not condition:
        raise ValueError(message)


def curve_records(frame, arm):
    """Retain formal bins/counts; distinguish undefined ratios from true zero."""
    rows = frame[frame.arm == arm].sort_values("mag_min").reset_index(drop=True)
    require(not rows.empty, f"Missing curve arm: {arm}")
    bins = rows[["mag_min", "mag_max"]].to_numpy()
    require(np.isfinite(bins).all() and (bins[:, 1] > bins[:, 0]).all(), "Invalid bins")
    require(len(np.unique(bins[:, 0])) == len(rows), "Duplicate magnitude bins")
    require((bins[:-1, 1] == bins[1:, 0]).all(), "Non-contiguous magnitude bins")
    counts = rows[["GT", "TP", "FP"]].to_numpy()
    require(np.isfinite(counts).all() and (counts >= 0).all(), "Invalid curve counts")
    require((counts == np.floor(counts)).all(), "Fractional curve counts")
    require((rows.TP <= rows.GT).all(), "TP exceeds GT")
    result = []
    for row in rows.itertuples(index=False):
        gt, tp, fp = int(row.GT), int(row.TP), int(row.FP)
        denominators = {"completeness": gt, "purity": tp + fp, "f1": gt + tp + fp}
        expected = {
            "completeness": tp / gt if gt else 0,
            "purity": tp / (tp + fp) if tp + fp else 0,
        }
        require(
            np.isclose(row.completeness, expected["completeness"], rtol=1e-14, atol=0),
            "Formal completeness disagrees with counts",
        )
        require(
            np.isclose(row.reference_mixed_axis_purity, expected["purity"], rtol=1e-14, atol=0),
            "Formal purity disagrees with counts",
        )
        result.append(
            {
                "mag_min": float(row.mag_min),
                "mag_max": float(row.mag_max),
                "mag_center": float((row.mag_min + row.mag_max) / 2),
                "GT": gt,
                "TP": tp,
                "FP": fp,
                "FN": gt - tp,
                "completeness": float(row.completeness) if gt else None,
                "purity": float(row.reference_mixed_axis_purity) if tp + fp else None,
                "f1": 2 * tp / (gt + tp + fp) if gt + tp + fp else None,
                "valid": {metric: denominator > 0 for metric, denominator in denominators.items()},
            }
        )
    return result


def crossing90(rows, metric):
    """Match the formal last downward 90% crossing between adjacent valid bins."""
    hits = []
    for left, right in zip(rows, rows[1:]):
        a, b = left[metric], right[metric]
        if a is not None and b is not None and a >= 0.9 > b:
            hits.append(
                left["mag_center"]
                + (0.9 - a) * (right["mag_center"] - left["mag_center"]) / (b - a)
            )
    return hits[-1] if hits else None


def validate_panel(group, arm, site):
    """Check both directions of the formal truth/detection association."""
    catalog, forced = group["catalogs"][arm], group["forced"][arm]
    detections = {r["detection_id"]: r for r in catalog}
    truths = {r["truth_index"] for r in group["truth"]}
    require(len(detections) == len(catalog), "Duplicate detection IDs")
    require(len(truths) == len(group["truth"]), "Duplicate truth IDs")
    require(
        len(forced) == len(truths) and {r["truth_index"] for r in forced} == truths,
        "Forced truth coverage differs",
    )
    tp = [r["detection_id"] for r in forced if r["detected"]]
    require(
        len(tp) == len(set(tp)) and set(tp) == {i for i, r in detections.items() if not r["fp"]},
        "Forced TP linkage differs from catalog",
    )
    require(all(r["detection_id"] == -1 for r in forced if not r["detected"]), "Invalid FN linkage")
    descriptor = group["segmentations"][arm]
    require(
        descriptor["shape"] in ([128, 128], [256, 256])
        and descriptor["shape"] == group["images"][arm]["shape"]
        and descriptor["dtype"] == "little-endian-int32",
        "Unexpected segmentation format",
    )
    values = np.fromfile(site / descriptor["path"], dtype="<i4")
    require(values.size == np.prod(descriptor["shape"]), "Invalid segmentation length")
    require(
        set(np.unique(values)) - {0} == {i + 1 for i in detections},
        "Segmentation label linkage differs",
    )
    require(
        group["catalog_parity"][arm]["exact"] and group["forced_parity"][arm]["exact"],
        "Source parity failed",
    )
    counts = group["counts"][arm]
    require(
        counts
        == {
            "tp": len(tp),
            "fp_retained": sum(bool(r["fp_retained"]) for r in catalog),
            "fp_excluded": sum(bool(r["fp"] and not r["fp_retained"]) for r in catalog),
            "detections": len(catalog),
        },
        "Catalog counts differ",
    )


def full_truth_bins(rows, magnitudes):
    """Extend boxplot bins to cover faint aperture truth without altering formal curves."""
    width = rows[0]["mag_max"] - rows[0]["mag_min"]
    low = min(rows[0]["mag_min"], np.floor(np.min(magnitudes) / width) * width)
    high = max(rows[-1]["mag_max"], (np.floor(np.max(magnitudes) / width) + 1) * width)
    edges = np.arange(low, high + width / 2, width)
    return [{"mag_min": float(a), "mag_max": float(b)} for a, b in zip(edges[:-1], edges[1:])]
