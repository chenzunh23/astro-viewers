export function visibleSource(row, magRange) {
  if (!magRange) return true;
  if (!Number.isFinite(row.MAG_APER)) {
    return row.injected_source === true;
  }
  return row.MAG_APER >= magRange[0] && row.MAG_APER <= magRange[1];
}

// Read frozen photometry only. Never remeasure display/LOD pixels.
export function sourceInspection(overlay, point, options = {}) {
  if (!overlay || !point) return null;
  const {
    showTruth,
    showTP,
    showFP,
    showExcluded,
    magRange,
    tolerance = 2,
  } = options;
  const visible = (r) => visibleSource(r, magRange);
  const distance = (r) =>
    Math.hypot(r.X_IMAGE - 0.5 - point[0], r.Y_IMAGE - 0.5 - point[1]);
  const nearest = (rows, radius) =>
    rows
      .filter((r) => distance(r) <= radius)
      .sort((a, b) => distance(a) - distance(b))[0];
  const catalogs = (overlay.catalogs || []).filter(
    (r) =>
      visible(r) && (!r.fp ? showTP : r.fp_retained ? showFP : showExcluded),
  );
  let blind = nearest(catalogs, Math.max(2, tolerance));
  let truth, forced;
  if (blind) {
    forced = overlay.forced?.find((f) => f.detection_id === blind.detection_id);
    const truthId = blind.truth_index ?? forced?.truth_index;
    truth = overlay.truth?.find((t) => t.truth_index === truthId);
  } else if (showTruth) {
    truth = nearest(
      (overlay.truth || []).filter(visible),
      (overlay.aperture_radius_pixels ?? 4.5) + tolerance,
    );
    if (truth) {
      forced = overlay.forced?.find((f) => f.truth_index === truth.truth_index);
      blind = overlay.catalogs?.find(
        (c) => c.detection_id === forced?.detection_id,
      );
    }
  }
  if (!truth && !blind) return null;
  const kind = blind?.sam_detection
    ? "SAM 检出"
    : blind?.fp
    ? blind.fp_retained
      ? "FP"
      : "Excluded"
    : blind || forced?.detected
      ? "TP"
      : truth?.injected_source
        ? "注入"
        : "FN / GT";
  return { kind, truth, forced, blind, radius: overlay.aperture_radius_pixels };
}

export function forcedMagnitude(forced, truth) {
  if (Number.isFinite(forced?.forced_magnitude)) return forced.forced_magnitude;
  const flux = forced?.forced_flux;
  const reference = truth || forced;
  return flux > 0 &&
    reference?.FLUX_APER > 0 &&
    Number.isFinite(reference.MAG_APER)
    ? reference.MAG_APER - 2.5 * Math.log10(flux / reference.FLUX_APER)
    : null;
}
