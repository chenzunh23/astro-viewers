import assert from "node:assert/strict";
import test from "node:test";
import { firstDownwardCrossing } from "../src/depth-metrics.js";

const rows = (values) =>
  values.map((purity, i) => ({ mag_center: 27 + i, purity }));

test("50% uses first downward linear crossing, not faint rebound", () => {
  assert.equal(
    firstDownwardCrossing(rows([1, 0.7, 0.3, 0.9, 0]), "purity"),
    28.5,
  );
});

test("undefined and invalid bins are gaps, never zero or bridged", () => {
  for (const value of [null, undefined, NaN]) {
    assert.equal(firstDownwardCrossing(rows([1, value, 0.3]), "purity"), null);
  }
  const r = rows([1, 0.7, 0.3]);
  r[1].valid = { purity: false };
  assert.equal(firstDownwardCrossing(r, "purity"), null);
});

test("no extrapolation, ascending crossing, or fabricated missing depth", () => {
  for (const values of [[], [0.8, 0.6], [0.4, 0.2], [0.2, 0.7]]) {
    assert.equal(firstDownwardCrossing(rows(values), "purity"), null);
  }
  assert.equal(firstDownwardCrossing(rows([1, 0.5, 0.2]), "purity"), 28);
});
