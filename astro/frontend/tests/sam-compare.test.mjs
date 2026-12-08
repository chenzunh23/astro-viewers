import { strict as assert } from "node:assert";
import { test } from "node:test";
import { comparisonChoices, comparisonSelection } from "../src/sam-compare.js";

const keys = ["compact", "cumulative", "image-fusion", "sky-blue"];
const panels = Object.fromEntries(keys.map(key => [`${key}-sam-original`, { run_key: key,
  run_label: `${key} · e21`, input_variant: "sam", input_source: "original" }]));
panels["image-fusion-sam-mock"] = {};
const choices = comparisonChoices(panels, { "image-fusion-sam-mock": "Fusion · 原观测 + mock" });
const opts = { input: "", mode: "compare", hidden: [], focus: "" };

test("preserve four-run order; switching to single does not change the compare selection", () => {
  assert.deepEqual(comparisonSelection(choices, opts).ids, keys.map(k => `${k}-sam-original`));
  const filtered = { ...opts, hidden: ["compact", "sky-blue"] };
  assert.deepEqual(comparisonSelection(choices, filtered).ids, ["cumulative-sam-original", "image-fusion-sam-original"]);
  assert.deepEqual(comparisonSelection(choices, { ...filtered, mode: "single", focus: "sky-blue" }).ids, ["sky-blue-sam-original"]);
  assert.deepEqual(comparisonSelection(choices, filtered).ids, ["cumulative-sam-original", "image-fusion-sam-original"]);
});

test("legacy arm identifiers, mock coverage and empty selection work", () => {
  assert.deepEqual(comparisonSelection(choices, { ...opts, input: "sam-mock", mode: "single", focus: "compact" }).ids,
    ["image-fusion-sam-mock"]);
  assert.deepEqual(comparisonSelection(choices, { ...opts, hidden: keys }).ids, []);
  assert.deepEqual(comparisonSelection(comparisonChoices({}, {}), opts).ids, []);
});
