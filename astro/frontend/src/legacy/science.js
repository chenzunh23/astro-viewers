export function percentile(values, percent) {
  const sorted = Array.from(values).sort((a, b) => a - b);
  const index = ((sorted.length - 1) * percent) / 100;
  const lo = Math.floor(index),
    hi = Math.ceil(index);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (index - lo);
}

export function zscaleLimits(values, contrast = 0.25, maxSamples = 1000) {
  const stride = Math.max(1, Math.floor(values.length / maxSamples));
  const sample = [];
  for (
    let index = 0;
    index < values.length && sample.length < maxSamples;
    index += stride
  ) {
    if (Number.isFinite(values[index])) sample.push(values[index]);
  }
  sample.sort((a, b) => a - b);
  if (sample.length < 5) return [sample[0] ?? 0, sample.at(-1) ?? 1];

  const mask = new Array(sample.length).fill(true);
  let intercept = sample[Math.floor(sample.length / 2)],
    slope = 0;
  for (let iteration = 0; iteration < 5; iteration += 1) {
    let count = 0,
      sx = 0,
      sy = 0,
      sxx = 0,
      sxy = 0;
    for (let index = 0; index < sample.length; index += 1) {
      if (!mask[index]) continue;
      count += 1;
      sx += index;
      sy += sample[index];
      sxx += index * index;
      sxy += index * sample[index];
    }
    if (count < 5) break;
    const denominator = count * sxx - sx * sx;
    if (!(denominator > 0)) break;
    slope = (count * sxy - sx * sy) / denominator;
    intercept = (sy - slope * sx) / count;
    let squared = 0;
    for (let index = 0; index < sample.length; index += 1) {
      if (mask[index])
        squared += (sample[index] - (intercept + slope * index)) ** 2;
    }
    const sigma = Math.sqrt(squared / Math.max(1, count - 1));
    if (!(sigma > 0)) break;
    let retained = 0,
      changed = false;
    for (let index = 0; index < sample.length; index += 1) {
      const keep =
        Math.abs(sample[index] - (intercept + slope * index)) <= 2.5 * sigma;
      changed ||= keep !== mask[index];
      mask[index] = keep;
      if (keep) retained += 1;
    }
    if (!changed || retained < 5) break;
  }
  if (!(slope > 0)) return [sample[0], sample.at(-1)];
  const centerIndex = (sample.length - 1) / 2;
  const center = sample[Math.floor(centerIndex)];
  const low = Math.max(sample[0], center - (centerIndex * slope) / contrast);
  const high = Math.min(
    sample.at(-1),
    center + ((sample.length - 1 - centerIndex) * slope) / contrast,
  );
  return high > low ? [low, high] : [sample[0], sample.at(-1)];
}

export function segmentationColor(label) {
  if (label === 0) return [0, 0, 0];
  const hue = (label * 0.618033988749895) % 1;
  const sector = Math.floor(hue * 6),
    fraction = hue * 6 - sector;
  const low = 0.2,
    rising = low + (1 - low) * fraction,
    falling = 1 - (1 - low) * fraction;
  const values = [
    [1, rising, low],
    [falling, 1, low],
    [low, 1, rising],
    [low, falling, 1],
    [rising, low, 1],
    [1, low, falling],
  ][sector];
  return values.map((value) => Math.round(255 * value));
}

export function displayXY(row, height = 128) {
  return [row.X_IMAGE - 1, height - row.Y_IMAGE];
}
