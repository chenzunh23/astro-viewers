// Display mapping only: these helpers never receive or mutate scientific pixels.
const MAX_VALUE = Number.MAX_VALUE / 4;
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const position = (value) => clamp(Number.isFinite(value) ? value : 0.5, 0, 1);

export function windowLimits(center, width) {
  center = Number.isFinite(center) ? clamp(center, -MAX_VALUE, MAX_VALUE) : 0;
  const resolution = Math.max(1e-300, Math.abs(center) * Number.EPSILON * 8);
  width =
    Number.isFinite(width) && width > 0 ? width : Math.abs(center) * 1e-6 || 1;
  width = clamp(width, resolution, MAX_VALUE * 2);
  return [center - width / 2, center + width / 2];
}

export function normalizeLimits(limits) {
  let low = limits?.[0],
    high = limits?.[1];
  if (!Number.isFinite(low) && !Number.isFinite(high)) return [0, 1];
  if (!Number.isFinite(low)) low = high;
  if (!Number.isFinite(high)) high = low;
  low = clamp(low, -MAX_VALUE, MAX_VALUE);
  high = clamp(high, -MAX_VALUE, MAX_VALUE);
  if (high < low) [low, high] = [high, low];
  if (high === low) return windowLimits(low, 0);
  return [low, high];
}

export function displayWindow(limits) {
  const [low, high] = normalizeLimits(limits);
  return { center: low / 2 + high / 2, width: high - low };
}

// Derive the slider domain from a fixed image overview, never from each redraw.
// The active window is included so manually entered cuts remain reachable.
export function adjustmentDomain(bounds, limits) {
  const [low, high] = normalizeLimits(bounds ?? limits);
  const { center, width } = displayWindow(limits);
  const referenceWidth = high - low;
  return Object.freeze({
    centerLow: Math.min(low, center),
    centerHigh: Math.max(high, center),
    minLogWidth: Math.min(
      Math.max(-300, Math.log10(referenceWidth) - 5),
      Math.log10(width),
    ),
    maxLogWidth: Math.max(
      Math.min(307, Math.log10(referenceWidth) + 2),
      Math.log10(width),
    ),
  });
}

export function brightnessPosition(limits, domain) {
  const { center } = displayWindow(limits);
  return position(
    (domain.centerHigh - center) / (domain.centerHigh - domain.centerLow),
  );
}

export function brightnessLimits(limits, value, domain) {
  // Right = brighter: a lower center maps the same pixel to a lighter shade.
  const p = position(value);
  const center = (1 - p) * domain.centerHigh + p * domain.centerLow;
  return windowLimits(center, displayWindow(limits).width);
}

export function contrastPosition(limits, domain) {
  const logWidth = Math.log10(displayWindow(limits).width);
  return position(
    (domain.maxLogWidth - logWidth) / (domain.maxLogWidth - domain.minLogWidth),
  );
}

export function contrastLimits(limits, value, domain) {
  // Equal slider travel changes width by an equal ratio; right = narrower.
  const p = position(value);
  const logWidth = (1 - p) * domain.maxLogWidth + p * domain.minLogWidth;
  return windowLimits(displayWindow(limits).center, 10 ** logWidth);
}
