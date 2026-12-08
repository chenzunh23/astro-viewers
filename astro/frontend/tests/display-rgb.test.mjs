import assert from "node:assert/strict";
import test from "node:test";
import { displayRgb } from "../src/display-rgb.js";

test("normal display is unchanged; inversion reverses only mapped intensity", () => {
  assert.deepEqual(displayRgb(5, 0), [0, 0, 0]);
  assert.deepEqual(displayRgb(5, 1), [255, 255, 255]);
  assert.deepEqual(displayRgb(5, 0, undefined, true), [255, 255, 255]);
  assert.deepEqual(displayRgb(5, 1, undefined, true), [0, 0, 0]);
  assert.deepEqual(displayRgb(5, .25, undefined, true), [191.25, 191.25, 191.25]);
});

test("colormap inversion reverses the palette without mutating it", () => {
  const palette = Object.freeze(Array.from({ length: 256 }, (_, i) => Object.freeze([i, 255-i, 11])));
  assert.deepEqual(displayRgb(5, 0, palette, true), [255, 0, 11]);
  assert.deepEqual(palette[0], [0, 255, 11]);
});

test("invalid-pixel indicators are not inverted", () => {
  assert.deepEqual(displayRgb(NaN, NaN, undefined, true), [72, 32, 91]);
  assert.deepEqual(displayRgb(Infinity, 1, [], true), [56, 66, 77]);
});
