import test from "node:test";
import assert from "node:assert/strict";
import {
  panView,
  zoomView,
  viewPoint,
  requestBox,
  layerStyle,
} from "../src/viewport.js";
test("zoom preserves off-center cursor position in FITS y-up coordinates", () => {
  const box = [0, 0, 128, 128],
    u = 0.27,
    v = 0.72;
  const next = zoomView(box, 0.5, u, v, 128, 128);
  assert.deepEqual(viewPoint(next, u, v), viewPoint(box, u, v));
  assert.deepEqual(zoomView(next, 2, u, v, 128, 128), box);
});
test("continuous pan follows screen pointer and works at fit", () => {
  assert.deepEqual(
    panView([0, 0, 128, 128], 20, 30, 256, 256, 128, 128),
    [-10, 15, 128, 128],
  );
  assert.deepEqual(
    panView([32, 32, 64, 64], 20, 30, 256, 256, 128, 128),
    [27, 39.5, 64, 64],
  );
});
test("edge requests remain legal while negative view origins show margins", () => {
  assert.deepEqual(
    requestBox([-10, 15, 128, 128], 128, 128),
    [0, 15, 118, 113],
  );
  assert.deepEqual(
    requestBox([80.2, 65.4, 64, 64], 128, 128),
    [80, 65, 48, 63],
  );
});
test("zoom preserves non-square image aspect and bounded positive spans", () => {
  for (const factor of [1e-20, 0.2, 0.8, 2, 1e20]) {
    const next = zoomView([0, 0, 200, 100], factor, 0.5, 0.5, 200, 100);
    assert.equal(next[2] / next[3], 2);
    assert.ok(next[3] >= 4 && next[2] <= 800);
  }
});
test("raster and vector overlay share CSS transform of the fetched native region", () => {
  const pixels = { box: [32, 32, 64, 64], shape: [64, 64], stride: 1 };
  assert.deepEqual(layerStyle(pixels, [32, 32, 64, 64]), {
    left: "0%",
    top: "0%",
    width: "100%",
    height: "100%",
  });
  assert.deepEqual(layerStyle(pixels, [16, 48, 64, 64]), {
    left: "25%",
    top: "25%",
    width: "100%",
    height: "100%",
  });
});

test("FITS catalog centers stay at the same native position at every LOD", async () => {
  const { catalogPoint } = await import("../src/viewport.js");
  for (const stride of [1, 2, 4, 8]) {
    const pixels = {
      box: [4, 8, 128, 128],
      shape: [128 / stride, 128 / stride],
      stride,
    };
    const [x, y] = catalogPoint(21, 25, pixels);
    assert.equal(pixels.box[0] + x * stride, 20.5);
    assert.equal(pixels.box[1] + (pixels.shape[0] - y) * stride, 24.5);
  }
});
