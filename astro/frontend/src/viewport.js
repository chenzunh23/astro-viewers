// Coordinates are native pixel edges, with FITS y increasing upwards.
export const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
export function constrainView(box, width, height) {
  const [x, y, w, h] = box;
  return [
    clamp(x, -w / 2, width - w / 2),
    clamp(y, -h / 2, height - h / 2),
    w,
    h,
  ];
}
export function panView(box, dx, dy, cssWidth, cssHeight, width, height) {
  return constrainView(
    [
      box[0] - (dx / cssWidth) * box[2],
      box[1] + (dy / cssHeight) * box[3],
      box[2],
      box[3],
    ],
    width,
    height,
  );
}
export function zoomView(box, factor, u, v, width, height) {
  const minimum = Math.min(1, Math.max(4 / width, 4 / height));
  const ratio = clamp((box[2] / width) * factor, minimum, 4);
  const w = width * ratio,
    h = height * ratio;
  return constrainView(
    [box[0] + u * (box[2] - w), box[1] + v * (box[3] - h), w, h],
    width,
    height,
  );
}
export function viewPoint(box, u, v) {
  return [box[0] + u * box[2], box[1] + v * box[3]];
}

// Catalogs are FITS 1-based centers; convert to native pixel edges before LOD.
export function catalogPoint(x, y, pixels) {
  return [
    (x - 0.5 - pixels.box[0]) / pixels.stride,
    pixels.shape[0] - (y - 0.5 - pixels.box[1]) / pixels.stride,
  ];
}
export function requestBox(box, width, height) {
  const x = clamp(Math.floor(box[0]), 0, width - 1);
  const y = clamp(Math.floor(box[1]), 0, height - 1);
  const right = clamp(Math.ceil(box[0] + box[2]), x + 1, width);
  const top = clamp(Math.ceil(box[1] + box[3]), y + 1, height);
  return [x, y, right - x, top - y];
}
export function layerStyle(pixels, box) {
  const w = pixels.shape[1] * pixels.stride;
  const h = pixels.shape[0] * pixels.stride;
  return {
    left: `${((pixels.box[0] - box[0]) / box[2]) * 100}%`,
    top: `${((box[1] + box[3] - pixels.box[1] - h) / box[3]) * 100}%`,
    width: `${(w / box[2]) * 100}%`,
    height: `${(h / box[3]) * 100}%`,
  };
}
