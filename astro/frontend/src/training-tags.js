// Navigation projection only: training facts stay in their original model document.
// Test-result bands must never be used to infer training bands.
const knownFamilies = [
  "H/2",
  "H/8",
  "ASTERIS",
  "PrefixQuery",
  "KDA",
  "1to1",
  "Input-prefix",
  "Coadd",
];
const number = (v) => typeof v === "number" && Number.isFinite(v);
const compactStep = (n) => (n % 1000 === 0 ? `${n / 1000}k` : String(n));

function familyOf(model) {
  if (knownFamilies.includes(model.family)) return model.family;
  const label = model.label || "";
  for (const family of knownFamilies)
    if (label.toLowerCase().includes(family.toLowerCase())) return family;
  if (/1→1/.test(label)) return "1to1";
  if (model.family === "scn_input_prefix_coadd") return "Input-prefix";
  return model.family && model.family !== "历史模型"
    ? model.family
    : "历史模型";
}

function scopeOf(model, family) {
  const t = model.training || {};
  if (family === "Coadd") return "共享基线";
  if (t.training_scope) return String(t.training_scope);
  const dataset = String(t.dataset || "");
  if (/hsc/i.test(dataset)) return "HSC 多波段";
  if (/ztf/i.test(dataset)) return "ZTF 多波段";
  if (/btrain|b_train/i.test(dataset)) return "JWST 蓝端";
  if (/rtrain|r_train/i.test(dataset)) return "JWST 红端";
  if (t.bands?.length)
    return `${t.survey || ""} ${t.bands.length === 1 ? t.bands[0] : "多波段"}`.trim();
  // Explicit historical labels and official weight names are useful provenance.
  const text = [model.label, t.official_model, t.model_name].join(" ");
  if (/nrcshort|\bblue\b|\bbtrain\b|蓝端/i.test(text)) return "JWST 蓝端";
  if (/nrclong|\bred\b|\brtrain\b|红端/i.test(text)) return "JWST 红端";
  return "训练波段未登记";
}

export function trainingPresentation(model) {
  const t = model.training || {};
  const loss = typeof t.loss === "object" && t.loss ? t.loss : {};
  const label = model.label || "";
  const family = familyOf(model),
    scope = scopeOf(model, family);
  const tags = [];
  const add = (key, value, text, priority, source) => {
    if (value != null && text)
      tags.push({
        key,
        value: String(value),
        label: text,
        priority,
        source,
        kind: "config",
      });
  };
  let enabled = loss.enabled;
  if (enabled == null && number(t.injection_weight))
    enabled = t.injection_weight > 0;
  if (enabled == null && /无\s*injection|no\s*injection/i.test(label))
    enabled = false;
  if (enabled === false)
    add("injection", "none", "无 injection", 10, "训练配置 / 历史登记");
  else if (enabled === true) {
    const response = loss.response_loss;
    add(
      "injection",
      response || "enabled",
      response ? `${response} injection` : "injection",
      10,
      "training.loss / injection_weight",
    );
    const weight = loss.weight ?? t.injection_weight;
    if (number(weight))
      add("weight", weight, `w=${weight}`, 45, "注入监督权重");
    const snr =
      number(loss.snr_min) && number(loss.snr_max)
        ? [loss.snr_min, loss.snr_max]
        : t.aperture_snr;
    if (Array.isArray(snr) && snr.length === 2)
      add(
        "snr",
        snr.join("–"),
        `SNR ${snr.join("–")}`,
        50,
        "注入孔径 SNR 范围",
      );
    if (response === "aperture" && number(loss.loss_aperture_radius))
      add(
        "loss_aperture",
        loss.loss_aperture_radius,
        `r=${loss.loss_aperture_radius}px`,
        40,
        "训练 loss 孔径半径；不是 SNR 或评测孔径",
      );
  }
  if (t.target_weighted_supervision != null)
    add(
      "target_weight",
      t.target_weighted_supervision,
      t.target_weighted_supervision ? "target-weighted" : "unweighted",
      15,
      "training.target_weighted_supervision",
    );
  const pre = t.preprocessor || {};
  if (pre.clip_sigma_policy)
    add(
      "clip_sigma",
      pre.clip_sigma_policy,
      pre.clip_sigma_policy === "normalization_sigma"
        ? "clip σ=归一化 σ"
        : `clip σ=${pre.clip_sigma_policy}`,
      15,
      "training.preprocessor.clip_sigma_policy",
    );
  if (pre.sigma_policy)
    add(
      "sigma",
      pre.sigma_policy,
      `σ: ${pre.sigma_policy}`,
      35,
      "training.preprocessor.sigma_policy",
    );
  if (number(loss.clip_upper_sigma))
    add(
      "clip",
      loss.clip_upper_sigma,
      `clip ≤${loss.clip_upper_sigma}σ`,
      30,
      "训练上限 clipping",
    );
  if (t.dataset) {
    const dataset = String(t.dataset);
    if (/clean/i.test(dataset))
      add("dataset_version", "clean", "clean", 20, "training.dataset");
    else if (/[br]_train_datasets/i.test(dataset))
      add("dataset_version", "original", "原版数据", 20, "training.dataset");
    else add("dataset", dataset, dataset, 65, "training.dataset");
  }
  if (number(t.input_frames)) {
    // The <= qualifier must be explicitly registered; max input alone does not prove variable lengths.
    const variable = t.variable_length === true || label.includes("≤");
    add(
      "frames",
      `${variable ? "≤" : ""}${t.input_frames}`,
      `${variable ? "≤" : ""}${t.input_frames}帧`,
      30,
      "training.input_frames；变长标记来自配置或登记名称",
    );
  }
  if (t.sampler === "GlobalShuffleBatchSampler")
    add("sampler", t.sampler, "global mix", 60, "training.sampler");
  const init = t.initialization;
  if (init && typeof init === "object" && number(init.source_microstep))
    add(
      "initialization",
      init.source_microstep,
      `base${compactStep(init.source_microstep)}`,
      60,
      "初始化权重的 source_microstep；不是当前 checkpoint step",
    );
  else if (typeof init === "string") {
    const step = init.match(/step\s*(\d+)/i);
    if (step)
      add(
        "initialization",
        step[1],
        `base${compactStep(Number(step[1]))}`,
        60,
        "training.initialization",
      );
    else if (/fresh|scratch/i.test(init))
      add("initialization", "fresh", "从零训练", 60, "training.initialization");
  }
  if (number(t.epochs))
    add(
      "epochs",
      t.epochs,
      `${t.epochs} epochs`,
      100,
      "计划训练预算；不代表已完成 epoch 数",
    );
  if (number(t.lr)) add("lr", t.lr, `lr=${t.lr}`, 110, "training.lr");
  if (number(t.global_batch))
    add(
      "batch",
      t.global_batch,
      `batch=${t.global_batch}`,
      115,
      "全局训练 batch",
    );
  if (t.precision) add("precision", t.precision, t.precision, 120, "训练精度");
  if (number(t.max_optimizer_steps))
    add(
      "steps_budget",
      t.max_optimizer_steps,
      `预算 ${compactStep(t.max_optimizer_steps)} steps`,
      105,
      "训练步数上限；不代表已完成",
    );

  // Keep useful historical qualifiers when the corresponding structured field is absent.
  const have = (key) => tags.some((tag) => tag.key === key);
  for (const part of label
    .split(/\s*·\s*/)
    .map((p) => p.trim())
    .filter(Boolean)) {
    if (/^(20\d{2}-?\d{2}-?\d{2}|blue|red|HSC|ZTF)$/i.test(part)) continue;
    if (part === family || part === scope) continue;
    if (/^≤?\d+帧$/.test(part)) {
      if (!have("frames")) add("frames", part, part, 30, "历史登记名称");
      continue;
    }
    if (/^base\d+k?$/i.test(part)) {
      if (!have("initialization"))
        add("initialization", part, part, 60, "历史登记名称");
      continue;
    }
    if (/^\d+\s*epochs?$/i.test(part)) {
      if (!have("epochs"))
        add("epochs", part, part, 100, "历史登记名称中的计划预算");
      continue;
    }
    if (
      /^(clean|global mix|SNR|pixel|aperture|injection|no injection|无 injection|target-weighted)/i.test(
        part,
      )
    ) {
      const key = /^clean/i.test(part)
        ? "dataset_version"
        : /^global mix/i.test(part)
          ? "sampler"
          : /^SNR/i.test(part)
            ? "snr"
            : /^target-weighted/i.test(part)
              ? "target_weight"
              : "injection";
      if (!have(key)) add(key, part, part, 35, "历史登记名称");
      continue;
    }
    if (/^old loss$/i.test(part)) {
      add("loss_recipe", "old", "old loss", 10, "历史登记名称");
      continue;
    }
    if (/^sigma_patch$/i.test(part)) {
      add("sigma_source", "sigma_patch", "sigma_patch", 15, "历史登记名称");
      continue;
    }
    const rest = part.replace(
      new RegExp(`^${family.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*`, "i"),
      "",
    );
    if (rest && rest !== family && !/^ASTERIS8_nrc(short|long)$/i.test(part))
      add(
        `legacy:${rest}`,
        rest,
        rest,
        80,
        "历史登记名称；完整来源可在训练策略中查看",
      );
  }
  return {
    title: `${family} · ${scope}`,
    modelFamily: family,
    trainingScope: scope,
    configTags: tags,
  };
}

export function rankTrainingTags(rows) {
  const groups = new Map();
  for (const row of rows.filter((m) => m.verified)) {
    const key = row.title;
    if (!groups.has(key)) groups.set(key, new Map());
    for (const tag of row.configTags) {
      const fields = groups.get(key);
      if (!fields.has(tag.key)) fields.set(tag.key, new Set());
      fields.get(tag.key).add(tag.value);
    }
  }
  return rows.map((row) => {
    const tags = row.configTags.map((tag) => ({
      ...tag,
      distinguishing: (groups.get(row.title)?.get(tag.key)?.size || 0) > 1,
    }));
    tags.sort(
      (a, b) =>
        a.priority -
          (a.distinguishing ? 25 : 0) -
          (b.priority - (b.distinguishing ? 25 : 0)) ||
        a.priority - b.priority ||
        a.key.localeCompare(b.key),
    );
    return { ...row, configTags: tags };
  });
}
