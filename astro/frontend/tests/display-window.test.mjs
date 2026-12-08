import test from "node:test";
import assert from "node:assert/strict";
import {
  adjustmentDomain,
  brightnessLimits,
  brightnessPosition,
  contrastLimits,
  contrastPosition,
  displayWindow,
  normalizeLimits,
  windowLimits,
} from "../src/display-window.js";

function close(actual, expected, tolerance = 1e-10) {
  assert.ok(
    Math.abs(actual - expected) <=
      Math.max(1e-300, Math.abs(expected) * tolerance),
    `${actual} != ${expected}`,
  );
}

test("brightness moves the center toward lower values while preserving width", () => {
  const cuts = [-1, 1],
    domain = adjustmentDomain([-5, 5], cuts);
  assert.equal(brightnessPosition(cuts, domain), 0.5);
  const next = brightnessLimits(cuts, 0.7, domain);
  close(displayWindow(next).center, -2);
  close(displayWindow(next).width, 2);
  assert.ok((0 - next[0]) / (next[1] - next[0]) > 0.5);
});

test("display contrast keeps center and changes width by a constant ratio", () => {
  const cuts = [-0.00002, 0.00006],
    domain = adjustmentDomain([-0.001, 0.002], cuts);
  const windows = [0.2, 0.3, 0.4].map((p) =>
    displayWindow(contrastLimits(cuts, p, domain)),
  );
  for (const window of windows) close(window.center, 0.00002);
  close(
    windows[0].width / windows[1].width,
    windows[1].width / windows[2].width,
  );
  assert.ok(windows[2].width < windows[0].width);
  close(contrastPosition(contrastLimits(cuts, 0.3, domain), domain), 0.3);
});

test("a frozen gesture domain gives the same result despite intermediate redraws", () => {
  const cuts = [-2, 4],
    domain = adjustmentDomain([-10, 20], cuts);
  let brightness = cuts,
    contrast = cuts;
  for (const p of [0.1, 0.5, 0.8]) {
    brightness = brightnessLimits(brightness, p, domain);
    contrast = contrastLimits(contrast, p, domain);
    close(brightnessPosition(brightness, domain), p);
    close(contrastPosition(contrast, domain), p);
  }
  for (let i = 0; i < 2; i++) {
    close(brightness[i], brightnessLimits(cuts, 0.8, domain)[i]);
    close(contrast[i], contrastLimits(cuts, 0.8, domain)[i]);
  }
});

test("explicit cuts outside the overview remain reachable and bounds are clamped", () => {
  const cuts = [90, 110],
    domain = adjustmentDomain([0, 1], cuts);
  assert.equal(brightnessPosition(cuts, domain), 0);
  assert.deepEqual(
    brightnessLimits(cuts, -2, domain),
    brightnessLimits(cuts, 0, domain),
  );
  assert.deepEqual(
    contrastLimits(cuts, 2, domain),
    contrastLimits(cuts, 1, domain),
  );
  assert.ok(Object.isFrozen(domain));
});

test("nonfinite, constant, reversed, and extreme values yield finite ordered cuts", () => {
  for (const raw of [
    undefined,
    [NaN, Infinity],
    [0, 0],
    [1e-30, 1e-30],
    [5, -5],
    [-Number.MAX_VALUE, Number.MAX_VALUE],
  ]) {
    const cuts = normalizeLimits(raw),
      domain = adjustmentDomain(raw, cuts);
    for (const candidate of [
      cuts,
      brightnessLimits(cuts, NaN, domain),
      contrastLimits(cuts, 1, domain),
      windowLimits(displayWindow(cuts).center, 0),
    ]) {
      assert.ok(candidate.every(Number.isFinite), String(candidate));
      assert.ok(candidate[1] > candidate[0], String(candidate));
    }
    assert.ok(Number.isFinite(brightnessPosition(cuts, domain)));
    assert.ok(Number.isFinite(contrastPosition(cuts, domain)));
  }
});

test("astronomical small windows retain their scale and inputs remain untouched", () => {
  const cuts = Object.freeze([-2e-20, 3e-20]),
    bounds = Object.freeze([-1e-18, 1e-18]);
  const domain = adjustmentDomain(bounds, cuts);
  const same = contrastLimits(cuts, contrastPosition(cuts, domain), domain);
  close(same[0], cuts[0]);
  close(same[1], cuts[1]);
  assert.deepEqual(cuts, [-2e-20, 3e-20]);
  assert.deepEqual(bounds, [-1e-18, 1e-18]);
});
