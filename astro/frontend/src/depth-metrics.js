// Use the complete frozen curve, never the displayed magnitude range.
// Take the first downward crossing; a faint-end purity rebound is not depth.
export function firstDownwardCrossing(rows, metric, threshold = 0.5) {
  let previous = null;
  for (const row of rows || []) {
    const x = row.mag_center;
    const y = row[metric];
    if (
      !Number.isFinite(x) ||
      !Number.isFinite(y) ||
      row.valid?.[metric] === false
    ) {
      previous = null;
      continue;
    }
    if (y === threshold) return x;
    if (previous && x > previous.x && previous.y > threshold && y < threshold) {
      return (
        previous.x +
        ((threshold - previous.y) * (x - previous.x)) / (y - previous.y)
      );
    }
    previous = { x, y };
  }
  return null;
}

export const curveMetrics = [
  { field: "completeness", title: "Completeness", high: "C90", half: "C50" },
  { field: "purity", title: "Purity", high: "P90", half: "P50" },
  { field: "f1", title: "F1", high: "F1-90", half: "F1-50" },
];
