// The native SAM browser's cyan / magenta / yellow / green / violet / orange.
export const palette = [[0,210,255], [255,40,140], [255,215,10], [55,220,55], [165,100,255], [255,115,20]];

export function packedLayer(data) {
  const packed = Uint8Array.from(atob(data.packed), (ch) => ch.charCodeAt(0));
  const instances = data.instances
    .map(([row, x0, y0, x1, y1, offset, area]) => ({ row, x0, y0, x1, y1, offset, area }))
    .sort((a, b) => b.area - a.area || a.row - b.row);
  // Avoid repeating a color on nearby contours when possible. Use the fixed
  // proposal-ID palette for a deterministic start, then resolve local clashes.
  for (const [i, mask] of instances.entries()) {
    const conflicts = new Array(palette.length).fill(0);
    for (let j = 0; j < i; j++) {
      const other = instances[j];
      if (mask.x0 <= other.x1 + 1 && other.x0 <= mask.x1 + 1 &&
          mask.y0 <= other.y1 + 1 && other.y0 <= mask.y1 + 1) conflicts[other.color]++;
    }
    mask.color = mask.row % palette.length;
    for (let k = 1; k < palette.length; k++) {
      const c = (mask.row + k) % palette.length;
      if (conflicts[c] < conflicts[mask.color]) mask.color = c;
    }
  }
  const candidates = data.alternatives && {
    ...data.alternatives,
    packed: Uint8Array.from(atob(data.alternatives.packed), (ch) => ch.charCodeAt(0)),
  };
  return { width: data.width, height: data.height, instances, packed, candidates };
}

export function candidateLayer(layer, row, token) {
  const { candidates } = layer;
  const record = candidates.records.find((item) => item[0] === row && item[1] === token);
  const color = layer.instances.find((instance) => instance.row === row)?.color ?? row % palette.length;
  const instances = record ? [{ row, x0: record[2], y0: record[3], x1: record[4], y1: record[5],
    offset: record[6], area: candidates.area[row][token], color }] : [];
  return { width: layer.width, height: layer.height, packed: candidates.packed, instances };
}

export function contains(layer, mask, x, y) {
  if (x < mask.x0 || x > mask.x1 || y < mask.y0 || y > mask.y1) return false;
  const bit = (y - mask.y0) * (mask.x1 - mask.x0 + 1) + (x - mask.x0);
  return (layer.packed[mask.offset + (bit >> 3)] & (128 >> (bit & 7))) !== 0;
}

export function masksAt(layer, point) {
  const x = Math.floor(point[0]), y = Math.floor(point[1]);
  return layer.instances.filter((mask) => contains(layer, mask, x, y)).reverse();
}

export function paintMasks(layer, { only = null, selected = null, outline = true } = {}) {
  const values = new Uint8ClampedArray(layer.width * layer.height * 4);
  const paint = (mask, highlight) => {
    const [r,g,b] = palette[mask.color];
    for (let y = mask.y0; y <= mask.y1; y++) {
      for (let x = mask.x0; x <= mask.x1; x++) {
        if (!contains(layer, mask, x, y)) continue;
        const rim = (outline || highlight) && (
          !contains(layer, mask, x - 1, y) || !contains(layer, mask, x + 1, y)
          || !contains(layer, mask, x, y - 1) || !contains(layer, mask, x, y + 1)
        );
        if (highlight && !rim) continue;
        const i = (y * layer.width + x) * 4;
        values[i] = highlight ? 255 : r;
        values[i + 1] = highlight ? 255 : g;
        values[i + 2] = highlight ? 255 : b;
        values[i + 3] = rim ? 255 : 77;
      }
    }
  };
  for (const mask of layer.instances) if (only == null || only === mask.row) paint(mask, false);
  if (selected != null) {
    const mask = layer.instances.find((m) => m.row === selected);
    if (mask) paint(mask, true);
  }
  return { width: layer.width, height: layer.height, values };
}

export function detailBox(layer, mask) {
  const inset = 10, minSize = 48;
  const size = Math.max(minSize, Math.max(mask.x1 - mask.x0, mask.y1 - mask.y0) + 1 + inset * 2);
  const width = Math.min(layer.width, size), height = Math.min(layer.height, size);
  const x = Math.max(0, Math.min(layer.width - width, Math.floor((mask.x0 + mask.x1 + 1 - width) / 2)));
  const y = Math.max(0, Math.min(layer.height - height, Math.floor((mask.y0 + mask.y1 + 1 - height) / 2)));
  return [x, y, width, height];
}
