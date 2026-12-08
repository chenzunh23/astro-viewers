// Presentation-only metadata. Never rewrite model/checkpoint identities or labels in the registry.
import { trainingPresentation, rankTrainingTags } from "./training-tags.js";
export const NAVIGATION_KEY = "astro-viewer.model-navigation.v1";
export const SORT_KEY = "astro-viewer.model-sort.v1";
export const VISIT_KEY = "astro-viewer.model-visit.v1";
export const SORT_MODES = {
  recent: "最近使用",
  added: "最新添加",
  frequent: "最常使用",
};
const datePattern =
  /(?<!\d)(20\d{2})-?(0[1-9]|1[0-2])-?(0[1-9]|[12]\d|3[01])(?!\d)/g;

export function datesIn(value) {
  return [...String(value || "").matchAll(datePattern)]
    .map((m) => `${m[1]}-${m[2]}-${m[3]}`)
    .filter((date) => {
      const d = new Date(date);
      return Number.isFinite(+d) && d.toISOString().slice(0, 10) === date;
    });
}

export function cleanModelLabel(label) {
  return String(label || "")
    .replace(datePattern, (match) => (datesIn(match).length ? "" : match))
    .split(/\s*·\s*/)
    .map((s) => s.trim())
    .filter(Boolean)
    .join(" · ")
    .replace(/^[\s|,–—]+|[\s|,–—]+$/g, "");
}

export function modelRows(data) {
  const rows = (data?.models || []).map((m) => {
    const checkpoints = data.checkpoints.filter((c) => c.model_id === m.id);
    const registrations = data.registrations.filter((r) => r.model_id === m.id);
    const sourceDates = registrations.flatMap((r) =>
      (r.run_ids || []).flatMap(datesIn),
    );
    const checkpointDates = checkpoints.flatMap((c) => datesIn(c.path));
    const resultDates = data.results
      .filter((r) => r.model_id === m.id)
      .flatMap((r) => datesIn(r.date));
    // Prefer an explicit experiment date, then its originating training run; never last refresh.
    const candidates = [
      datesIn(m.date || m.created_at),
      datesIn(m.label),
      sourceDates,
      checkpointDates,
      resultDates,
      datesIn(m.id),
      registrations.flatMap((r) => datesIn(r.registered_at)),
    ];
    const date =
      m.id === "coadd" ? "" : candidates.find((d) => d.length)?.sort()[0] || "";
    const customTags = data.model_tags?.[m.id] || [];
    const tags = [
      ...new Set([...(Array.isArray(m.tags) ? m.tags : []), ...customTags]),
    ];
    return {
      ...m,
      ...trainingPresentation(m),
      ...(data.model_details?.[m.id] || {}),
      checkpointSteps: checkpoints.map((c) => c.step),
      ...(data.model_navigation?.[m.id] || {}),
      label: cleanModelLabel(m.label) || m.label,
      originalLabel: m.label,
      date,
      checkpointCount: checkpoints.length,
      tags,
      customTags,
    };
  });
  // Rank against the full family / training-scope cohort, never the current search subset.
  return rankTrainingTags(rows).map((row) => ({
    ...row,
    trainingDomain: row.trainingScope.startsWith("HSC")
      ? "HSC"
      : row.trainingScope.startsWith("JWST")
        ? "JWST"
        : "未登记",
    tags: [...new Set([...row.configTags.map((t) => t.label), ...row.tags])],
  }));
}

export function readNavigation(storage) {
  try {
    const data = JSON.parse(storage.getItem(NAVIGATION_KEY) || "{}");
    if (!data || typeof data !== "object") return {};
    return Object.fromEntries(
      Object.entries(data)
        .filter(([, p]) => p && typeof p === "object")
        .map(([id, p]) => [
          id,
          {
            pinned: p.pinned === true,
            useCount:
              Number.isSafeInteger(p.useCount) && p.useCount > 0
                ? p.useCount
                : 0,
            lastUsed:
              Number.isFinite(p.lastUsed) && p.lastUsed > 0 ? p.lastUsed : 0,
          },
        ]),
    );
  } catch {
    return {};
  }
}

export function touchModels(preferences, ids, now = Date.now()) {
  // A click still advances recency if the system clock moves backwards.
  const stamp = Math.max(
    now,
    ...Object.values(preferences).map((p) => (p.lastUsed || 0) + 1),
  );
  const next = { ...preferences };
  for (const id of new Set(ids.filter(Boolean)))
    next[id] = {
      ...next[id],
      lastUsed: stamp,
      useCount: (next[id]?.useCount || 0) + 1,
    };
  return next;
}

export function orderedModels(
  rows,
  preferences,
  query = "",
  tag = "",
  mode = "recent",
) {
  const words = query.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  return rows
    .filter((m) => {
      const haystack = [
        m.label,
        m.title,
        m.originalLabel,
        m.id,
        m.date,
        m.family,
        m.training?.dataset,
        ...(m.checkpointSteps || []).flatMap((s) => [s, `step${s}`]),
        m.display_name,
        ...m.tags,
      ]
        .join(" ")
        .toLocaleLowerCase();
      return (
        (!tag || m.tags.includes(tag)) &&
        words.every((w) =>
          /^#\d+$/.test(w)
            ? Number(w.slice(1)) === (m.model_no || m.added_seq)
            : haystack.includes(w),
        )
      );
    })
    .sort((a, b) => {
      const recent =
        (preferences[b.id]?.lastUsed || 0) - (preferences[a.id]?.lastUsed || 0);
      const added = (b.added_seq || 0) - (a.added_seq || 0);
      const frequency =
        (preferences[b.id]?.useCount || 0) - (preferences[a.id]?.useCount || 0);
      return (
        Number(preferences[b.id]?.pinned || false) -
          Number(preferences[a.id]?.pinned || false) ||
        (mode === "added"
          ? added
          : mode === "frequent"
            ? frequency || recent
            : recent) ||
        added ||
        b.date.localeCompare(a.date) ||
        a.id.localeCompare(b.id)
      );
    });
}

// Find a visible prefix fitting at most two rows, including the +N affordance.
export function collapsedTagCount(widths, width, moreWidth = 42, gap = 4) {
  if (width <= 0) return Math.min(widths.length, 3);
  const fits = (items) => {
    let rows = 1,
      used = 0;
    for (const item of items) {
      const w = Math.min(item, width);
      if (used && used + gap + w > width + 0.5) {
        rows++;
        used = 0;
      }
      used += (used ? gap : 0) + w;
    }
    return rows <= 2;
  };
  if (fits(widths)) return widths.length;
  for (let n = widths.length - 1; n >= 0; n--)
    if (fits([...widths.slice(0, n), moreWidth])) return n;
  return 0;
}

export const trainingTypes = {
  base: "基模",
  finetune: "微调",
  baseline: "共享基线",
  unknown: "类型未登记",
};
export function matchesModelFilters(model, filters = {}) {
  return Object.entries(filters).every(
    ([key, values]) =>
      !values?.length || values.includes(String(model[key] ?? "")),
  );
}
export function toggleModelFilter(filters, key, value) {
  const values = filters[key] || [];
  return {
    ...filters,
    [key]: values.includes(String(value))
      ? values.filter((v) => v !== String(value))
      : [...values, String(value)],
  };
}
export function modelSubtitle(m) {
  if (m.display_name) return m.display_name;
  const t = m.training || {};
  if (m.training_type === "base") return "基模";
  if (m.training_type === "baseline") return m.label;
  const parts = String(m.originalLabel || m.label)
    .split("·")
    .map((x) => x.trim())
    .filter(
      (x) =>
        x && !/^(H\/\d+|HSC|SUSAN|ASTERIS|red|blue|20\d\d-\d\d-\d\d)$/.test(x),
    );
  return parts.join(" · ") || t.dataset || "训练版本";
}
