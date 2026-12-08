// Read the frozen evaluator's values; never estimate a crossing from the viewport.
export function formalDepth90(series, metric, summary, allSeries) {
  if (!series) return null;
  const rows = (summary?.rows || []).filter(
    (r) => r.k === series.k && r.metric === metric,
  );
  const direct = rows.filter((r) => r.model === series.model);
  if (direct.length === 1) return { ...direct[0], baseline: false };
  if (direct.length > 1 || !series.source) return null;
  const paired = Object.values(allSeries || {}).filter(
    (s) => s.k === series.k && s.source === series.source && s.model !== series.model,
  );
  const references = rows.filter((r) => paired.some((s) => s.model === r.model));
  if (!references.length || references.some((r) => r.coadd_depth !== references[0].coadd_depth))
    return null;
  const depth = references[0].coadd_depth;
  return {
    k: series.k,
    model: series.model,
    metric,
    absolute_depth: depth,
    coadd_depth: depth,
    gain: Number.isFinite(depth) ? 0 : null,
    baseline: true,
  };
}
