import test from "node:test";
import assert from "node:assert/strict";
import { sourceInspection, forcedMagnitude } from "../src/source-inspection.js";
const truth = {
  truth_index: 12,
  X_IMAGE: 21,
  Y_IMAGE: 31,
  MAG_APER: 27,
  FLUX_APER: 1,
};
const blind = {
  detection_id: 4,
  X_IMAGE: 21.2,
  Y_IMAGE: 31.1,
  MAG_APER: 26.9,
  FLUX_APER: 1.1,
  fp: false,
};
const forced = {
  truth_index: 12,
  detection_id: 4,
  detected: true,
  forced_flux: 0.8,
  fractional_error: -0.2,
};
const overlay = {
  truth: [truth],
  catalogs: [blind],
  forced: [forced],
  aperture_radius_pixels: 5,
};
test("TP cross and GT aperture join exact frozen forced row in native edge coordinates", () => {
  const a = sourceInspection(overlay, [20.7, 30.6], { showTP: true });
  assert.equal(a.truth, truth);
  assert.equal(a.forced, forced);
  assert.equal(a.kind, "TP");
  const b = sourceInspection(overlay, [24.5, 30.5], { showTruth: true });
  assert.equal(b.forced, forced);
  assert.equal(b.blind, blind);
});
test("hidden markers and magnitude filters cannot trigger hover", () => {
  assert.equal(sourceInspection(overlay, [20.5, 30.5], {}), null);
  assert.equal(
    sourceInspection(overlay, [20.5, 30.5], {
      showTruth: true,
      showTP: true,
      magRange: [28, 30],
    }),
    null,
  );
  assert.equal(
    sourceInspection(overlay, [80, 80], { showTP: true, showTruth: true }),
    null,
  );
});
test("HSC old metadata magnitude derives from GT zero point; negative flux stays undefined", () => {
  assert.equal(forcedMagnitude(forced, truth), 27 - 2.5 * Math.log10(0.8));
  assert.equal(forcedMagnitude({ ...forced, forced_flux: -1 }, truth), null);
  assert.equal(
    forcedMagnitude({ ...forced, forced_magnitude: 28.123 }, truth),
    28.123,
  );
});
test("FP hover does not acquire unrelated GT; FN still has forced photometry", () => {
  const fp = { ...blind, detection_id: 9, fp: true, fp_retained: true };
  const a = sourceInspection({ ...overlay, catalogs: [fp] }, [20.7, 30.6], {
    showFP: true,
  });
  assert.equal(a.kind, "FP");
  assert.equal(a.truth, undefined);
  assert.equal(a.forced, undefined);
  const b = sourceInspection(
    {
      ...overlay,
      catalogs: [],
      forced: [{ ...forced, detected: false, detection_id: -1 }],
    },
    [20.5, 30.5],
    { showTruth: true },
  );
  assert.equal(b.kind, "FN / GT");
  assert.equal(b.forced.forced_flux, 0.8);
});
test("injection hover uses the selected source's frozen band flux and SNR", () => {
  const first = {
    ...truth,
    injected_source: true,
    INJECTED_FLUX: 16,
    SNR: 3.5,
    eval_subset: "weak_close_snr_le5",
  };
  const second = {
    ...first,
    truth_index: 13,
    X_IMAGE: 28,
    INJECTED_FLUX: 46,
    SNR: 9.25,
    eval_subset: "primary",
  };
  const options = { showTruth: true, magRange: [20, 40] };
  const current = { truth: [first, second], aperture_radius_pixels: 5 };
  const a = sourceInspection(current, [20.5, 30.5], options);
  const b = sourceInspection(current, [27.5, 30.5], options);
  assert.equal(a.kind, "注入");
  assert.equal(a.truth.SNR, 3.5);
  assert.equal(b.truth.INJECTED_FLUX, 46);
  assert.equal(b.truth.SNR, 9.25);
  const nextBand = { truth: [{ ...first, MAG_APER: undefined, SNR: 6.75 }] };
  assert.equal(sourceInspection(nextBand, [20.5, 30.5], options).truth.SNR, 6.75);
});
test("unmatched SAM proposals retain fractional FITS coordinates and are not labeled TP", () => {
  const sam = { detection_id: 3, X_IMAGE: 18.2, Y_IMAGE: 44.7, score: 2.5, sam_detection: true };
  const result = sourceInspection({ catalogs: [sam] }, [17.7, 44.2], { showTP: true });
  assert.equal(result.kind, "SAM 检出");
  assert.equal(result.blind, sam);
  assert.equal(result.truth, undefined);
  assert.equal(sourceInspection({ catalogs: [sam] }, [17.7, 44.2], {}), null);
});
