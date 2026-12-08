import { test } from "node:test";
import assert from "node:assert/strict";
import {
  cleanModelLabel,
  datesIn,
  modelRows,
  orderedModels,
  readNavigation,
  touchModels,
  collapsedTagCount,
} from "../src/model-navigation.js";

test("extract date from label without changing the registered scientific identity", () => {
  const label = "H/2 · red · pixel · 20260923";
  const data = {
    models: [{ id: "r", label, verified: true }],
    registrations: [],
    results: [],
    checkpoints: [],
    model_tags: { r: ["红端"] },
  };
  const [row] = modelRows(data);
  assert.equal(row.label, "H/2 · red · pixel");
  assert.equal(row.date, "2026-09-23");
  assert.equal(data.models[0].label, label);
  assert.ok(row.tags.includes("红端"));
  assert.equal(row.title, "H/2 · JWST 红端");
  assert.equal(cleanModelLabel("2026-09-24 · H/2 · 3sigma"), "H/2 · 3sigma");
  assert.equal(
    cleanModelLabel("H/2 · 32帧 · step 50000"),
    "H/2 · 32帧 · step 50000",
  );
  assert.deepEqual(datesIn("2026-02-31"), []);
});

test("training date precedes registration/import and coadd is timeless", () => {
  const rows = modelRows({
    models: [
      { id: "m", label: "H/2" },
      { id: "coadd", label: "Coadd" },
    ],
    registrations: [
      {
        model_id: "m",
        run_ids: ["2026-09-16_145239_model"],
        registered_at: "2026-09-24",
      },
    ],
    results: [
      { model_id: "m", date: "2026-09-25" },
      { model_id: "coadd", date: "2026-09-25" },
    ],
    checkpoints: [],
  });
  assert.equal(rows[0].date, "2026-09-16");
  assert.equal(rows[1].date, "");
});

const rows = [
  { id: "a", label: "蓝端 H/2", date: "2026-09-20", tags: ["基座"] },
  { id: "b", label: "红端 H/2", date: "2026-09-23", tags: ["injection"] },
  { id: "c", label: "HSC", date: "2026-09-24", tags: [] },
];
const ids = (r) => r.map((m) => m.id);
test("pins precede recency, untouched models use date, data polling does not reset MRU", () => {
  assert.deepEqual(ids(orderedModels(rows, {})), ["c", "b", "a"]);
  let prefs = touchModels({}, ["a"], 20);
  assert.deepEqual(ids(orderedModels(rows, prefs)), ["a", "c", "b"]);
  prefs = touchModels(prefs, ["b"], 10);
  assert.deepEqual(ids(orderedModels(rows, prefs)), ["b", "a", "c"]);
  prefs.a.pinned = true;
  assert.deepEqual(ids(orderedModels(rows, prefs)), ["a", "b", "c"]);
  assert.deepEqual(ids(orderedModels([...rows].reverse(), prefs)), [
    "a",
    "b",
    "c",
  ]);
  assert.equal(prefs.a.pinned, true);
});

test("search and tags intersect, match case-insensitively, empty set remains empty", () => {
  assert.deepEqual(ids(orderedModels(rows, {}, "H/2 红端", "injection")), [
    "b",
  ]);
  assert.deepEqual(ids(orderedModels(rows, {}, "INJECTION 2026-09")), ["b"]);
  assert.deepEqual(orderedModels(rows, {}, "HSC", "injection"), []);
});

test("malformed or disabled browser storage is recoverable", () => {
  assert.deepEqual(
    readNavigation({
      getItem() {
        throw Error();
      },
    }),
    {},
  );
  assert.deepEqual(readNavigation({ getItem: () => "null" }), {});
  assert.deepEqual(
    readNavigation({
      getItem: () => '{"a":null,"b":{"pinned":true,"lastUsed":"bad"}}',
    }),
    { b: { pinned: true, lastUsed: 0, useCount: 0 } },
  );
});

test("newest added follows immutable insertion order, frequent follows counts, pins always win", () => {
  const models = rows.map((r, i) => ({ ...r, added_seq: 10 - i }));
  let preferences = touchModels({}, ["b", "b"], 100);
  preferences = touchModels(preferences, ["b"], 200);
  preferences = touchModels(preferences, ["c"], 300);
  assert.equal(preferences.b.useCount, 2);
  assert.deepEqual(
    ids(orderedModels(models, preferences, "", "", "frequent")),
    ["b", "c", "a"],
  );
  assert.deepEqual(ids(orderedModels(models, preferences, "", "", "recent")), [
    "c",
    "b",
    "a",
  ]);
  assert.deepEqual(ids(orderedModels(models, preferences, "", "", "added")), [
    "a",
    "b",
    "c",
  ]);
  preferences.c.pinned = true;
  for (const mode of ["recent", "added", "frequent"])
    assert.equal(orderedModels(models, preferences, "", "", mode)[0].id, "c");
  const old = readNavigation({
    getItem: () => JSON.stringify({ a: { pinned: true, lastUsed: 555 } }),
  });
  assert.deepEqual(old.a, { pinned: true, lastUsed: 555, useCount: 0 });
});

test("tag packing reserves space for expansion and caps collapsed display at two rows", () => {
  assert.equal(collapsedTagCount([75, 40, 40], 160), 3);
  assert.equal(collapsedTagCount([100, 100, 100], 160), 2);
  assert.equal(collapsedTagCount([250, 250, 250], 160), 1);
});

test("training tags use source config, not test bands; disabled injection has no active weight or SNR", () => {
  const data = {
    models: [
      {
        id: "a",
        family: "H/2",
        label:
          "H/2 · red · clean · ≤8帧 · pixel w0.2 · base40k · 4epoch · 2026-09-24",
        verified: true,
        training: {
          dataset: "R_train_datasets_clean",
          input_frames: 8,
          epochs: 4,
          initialization: { source_microstep: 40000 },
          loss: {
            enabled: true,
            response_loss: "pixel",
            weight: 0.2,
            snr_min: 1,
            snr_max: 10,
          },
        },
      },
      {
        id: "b",
        family: "H/2",
        label: "H/2",
        verified: true,
        training: {
          dataset: "R_train_datasets",
          input_frames: 8,
          loss: { enabled: false, weight: 0.2, snr_min: 1, snr_max: 10 },
        },
      },
      { id: "c", family: "H/2", label: "H/2", training: {} },
    ],
    checkpoints: [],
    registrations: [],
    results: [{ model_id: "c", band: "F444W" }],
    model_navigation: { a: { added_seq: 42 } },
  };
  const before = JSON.stringify(data);
  const [a, b, c] = modelRows(data);
  assert.equal(a.title, "H/2 · JWST 红端");
  assert.equal(a.added_seq, 42);
  for (const label of [
    "clean",
    "pixel injection",
    "≤8帧",
    "w=0.2",
    "base40k",
    "4 epochs",
  ])
    assert.ok(a.tags.includes(label), label);
  assert.equal(b.title, a.title);
  assert.equal(c.title, "H/2 · 训练波段未登记");
  assert.ok(b.tags.includes("无 injection"));
  assert.ok(!b.configTags.some((t) => ["weight", "snr"].includes(t.key)));
  assert.ok(
    a.configTags.find((t) => t.key === "dataset_version").distinguishing,
  );
  assert.ok(
    a.configTags
      .find((t) => t.key === "epochs")
      .source.includes("不代表已完成"),
  );
  const rank = a.configTags.map((t) => t.key);
  assert.deepEqual(
    orderedModels([a, b, c], {}, "base40k")[0].configTags.map((t) => t.key),
    rank,
  );
  assert.equal(JSON.stringify(data), before);
});

test("number search is exact and structured family/domain filters compose", async () => {
  const { matchesModelFilters, toggleModelFilter } = await import(
    "../src/model-navigation.js"
  );
  const rows = [
    {
      id: "a",
      model_no: 4,
      label: "H/2",
      tags: [],
      date: "",
      modelFamily: "H/2",
      trainingDomain: "HSC",
    },
    {
      id: "b",
      model_no: 41,
      label: "H/2",
      tags: [],
      date: "",
      modelFamily: "H/2",
      trainingDomain: "JWST",
    },
  ];
  assert.deepEqual(
    orderedModels(rows, {}, "#4").map((x) => x.id),
    ["a"],
  );
  let filters = toggleModelFilter({}, "modelFamily", "H/2");
  filters = toggleModelFilter(filters, "trainingDomain", "HSC");
  assert.deepEqual(
    rows.filter((m) => matchesModelFilters(m, filters)).map((x) => x.id),
    ["a"],
  );
  filters = toggleModelFilter(filters, "trainingDomain", "JWST");
  assert.equal(rows.filter((m) => matchesModelFilters(m, filters)).length, 2);
});
