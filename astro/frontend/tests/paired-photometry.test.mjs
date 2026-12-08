import assert from "node:assert/strict";
import test from "node:test";
import {
  pairedLayout,
  visiblePairedSeries,
  clippedOutlierPath,
  pairedOperatorOptions,
  selectedPairedOperator,
} from "../src/paired-photometry.js";

test("measured aperture magnitudes stay exact and blank shares aligned panel coordinates", () => {
  const bins = [
    { mag: 28.352437, snr: 15 },
    { mag: 28.602437, snr: 12 },
  ];
  const layout = pairedLayout(bins, [28, 29]);
  assert.equal(layout.visible[0].mag, 28.352437);
  assert.equal(layout.blankX, layout.x(layout.blank));
  assert.ok(layout.blankX > layout.x(bins[1].mag));
  assert.equal(pairedLayout(bins, [30, 31]), null);
});

test("linear is the default and switching retains the requested operator", () => {
  const cohorts = [{ operator: "pipeline_r5" }, { operator: "linear_r5" }];
  assert.deepEqual(pairedOperatorOptions(cohorts), [
    "linear_r5",
    "pipeline_r5",
  ]);
  assert.equal(selectedPairedOperator(cohorts, ""), "linear_r5");
  assert.equal(selectedPairedOperator(cohorts, "pipeline_r5"), "pipeline_r5");
  assert.equal(selectedPairedOperator(cohorts, "linear_r5"), "linear_r5");
});

test("missing linear data is explicit and does not silently use corrected photometry", () => {
  const cohorts = [{ operator: "pipeline_r5" }];
  assert.equal(selectedPairedOperator(cohorts, ""), "linear_r5");
  assert.equal(
    cohorts.filter((c) => c.operator === selectedPairedOperator(cohorts, ""))
      .length,
    0,
  );
  assert.equal(selectedPairedOperator(cohorts, "pipeline_r5"), "pipeline_r5");
});

test("JWST native operator is preserved without inventing an HSC branch", () => {
  assert.deepEqual(pairedOperatorOptions([{ operator: "native" }]), ["native"]);
  assert.equal(selectedPairedOperator([{ operator: "native" }], ""), "native");
});

test("checkpoint visibility follows main arms; fixed controls remain individually hideable", () => {
  const series = [
    { id: "c", reference_control: true, matched_arms: [] },
    { id: "m1", matched_arms: ["a"] },
    { id: "m2", matched_arms: ["b"] },
  ];
  assert.deepEqual(
    visiblePairedSeries(series, ["b"], []).map((s) => s.id),
    ["c", "m2"],
  );
  assert.deepEqual(
    visiblePairedSeries(series, ["b"], ["c"]).map((s) => s.id),
    ["m2"],
  );
});

test("display clipping never modifies stored outliers or statistics", () => {
  const values = [-100, -1, 0, 1, 100];
  assert.equal(
    clippedOutlierPath(values, 20, (v) => 30 - v, -2, 2),
    "M20.00,31.00h0.7M20.00,30.00h0.7M20.00,29.00h0.7",
  );
  assert.deepEqual(values, [-100, -1, 0, 1, 100]);
});
