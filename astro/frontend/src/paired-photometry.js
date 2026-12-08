// Both panels use the same categorical blank slot after the measured GT magnitudes.
export function pairedLayout(bins, range, left = 72, right = 1080) {
  const visible = bins
    .map((b, slot) => ({ ...b, slot }))
    .filter((b) => b.mag >= range[0] - 1e-6 && b.mag <= range[1] + 1e-6);
  if (!visible.length) return null;
  const lo = visible[0].mag - 0.2;
  const blank = visible[visible.length - 1].mag + 0.65;
  const hi = blank + 0.25;
  const x = (mag) => left + ((mag - lo) / (hi - lo)) * (right - left);
  return {
    visible,
    lo,
    hi,
    blank,
    x,
    blankX: x(blank),
    blankStart: x(blank - 0.3),
  };
}

export function visiblePairedSeries(series, arms, hidden) {
  return series.filter(
    (s) =>
      !hidden.includes(s.id) &&
      (s.reference_control || s.matched_arms.some((a) => arms.includes(a))),
  );
}

export function clippedOutlierPath(values, cx, y, lo, hi) {
  return values
    .filter((v) => v >= lo && v <= hi)
    .map((v) => `M${cx.toFixed(2)},${y(v).toFixed(2)}h0.7`)
    .join("");
}

export const pairedOperatorLabels = {
  linear_r5: "线性 r5（不扣背景）",
  pipeline_r5: "r5 + Background2D + annulus",
  native: "JWST 原生测光",
};

export function pairedOperatorOptions(cohorts) {
  const present = new Set(cohorts.map((c) => c.operator));
  // HSC defaults to the requested linear operator even for an old response with
  // missing linear data. Show its absence instead of displaying corrected fluxes.
  if (present.has("pipeline_r5")) present.add("linear_r5");
  return Object.keys(pairedOperatorLabels).filter((op) => present.has(op));
}

export function selectedPairedOperator(cohorts, selected) {
  const options = pairedOperatorOptions(cohorts);
  return options.includes(selected) ? selected : options[0];
}
