// Pure display mapping. Never modify science samples or overlay colours.
export function displayRgb(value, intensity, colorMap, invert = false) {
  if (!Number.isFinite(value)) return colorMap ? [56, 66, 77] : [72, 32, 91];
  const shade = invert ? 1 - intensity : intensity;
  return colorMap?.[Math.round(shade * 255)] ?? [shade * 255, shade * 255, shade * 255];
}
