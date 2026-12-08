import React, { useCallback, useState } from "react";
import {
  ImagePanel,
  DisplayControls,
  DisplayLink,
  initialDisplay,
} from "./ImagePanel";
import { NavigationProvider } from "./NavigationLink";

export function GroupedVisual({
  entries,
  modelId,
}: {
  entries: any[];
  modelId: string;
}) {
  const [model, setModel] = useState(modelId);
  const models = Array.from(
    new Map(entries.map((v) => [v.model_id, v.label])).entries(),
  );
  const selectedModel = models.some(([id]) => id === model)
    ? model
    : models[0]?.[0];
  const rows = entries
    .filter((v) => v.model_id === selectedModel)
    .sort((a, b) => b.step - a.step);
  const [selection, setSelection] = useState("");
  const entry = rows.find((v) => v.id === selection) || rows[0];
  const [arm, setArm] = useState("seeing_sorted"),
    [group, setGroup] = useState(0);
  const groups = entry?.groups.filter((g: any) => g.arm === arm) || [];
  const item = groups.find((g: any) => g.group === group) || groups[0];
  const [display, setDisplay] = useState(initialDisplay),
    [linked, setLinked] = useState(true),
    [navigate, setNavigate] = useState(true);
  const [report, setReport] = useState<any>(null);
  const scope = [entry?.id, arm, item?.group].join(":");
  const reportKey = scope + ":" + display.contrast;
  const receive = useCallback(
    (limits: number[], bounds: number[], adjustmentBounds: number[]) => {
      setReport((old: any) =>
        old?.key === reportKey &&
        JSON.stringify([old.limits, old.bounds, old.adjustmentBounds]) ===
          JSON.stringify([limits, bounds, adjustmentBounds])
          ? old
          : { key: reportKey, limits, bounds, adjustmentBounds },
      );
    },
    [reportKey],
  );
  const current = report?.key === reportKey ? report : null;
  if (!entry)
    return (
      <section className="control-card">
        <h2>分组 visual</h2>
        <p>
          已注册训练完成分组验证后，这里会自动出现同一帧池的 seeing、weight 与
          shuffle 对照。
        </p>
      </section>
    );
  return (
    <>
      <section className="control-card">
        <h2>分组 visual · HSC-I 1,4 · tile 57</h2>
        <div className="row">
          <label>
            模型{" "}
            <select
              value={selectedModel}
              onChange={(e) => {
                setModel(e.target.value);
                setSelection("");
              }}
            >
              {models.map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Checkpoint{" "}
            <select
              value={entry.id}
              onChange={(e) => setSelection(e.target.value)}
            >
              {rows.map((v) => (
                <option key={v.id} value={v.id}>
                  step {v.step} · {v.run_id}
                </option>
              ))}
            </select>
          </label>
          <label>
            帧分组{" "}
            <select
              value={arm}
              onChange={(e) => {
                setArm(e.target.value);
                setGroup(0);
              }}
            >
              {["seeing_sorted", "weight_sorted", "pool_shuffled"].map((a) => (
                <option key={a}>{a}</option>
              ))}
            </select>
          </label>
          <label>
            Group{" "}
            <select
              value={item?.group ?? 0}
              onChange={(e) => setGroup(+e.target.value)}
            >
              {groups.map((g: any) => (
                <option key={g.group} value={g.group}>
                  {g.group} · K={g.k}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p>
          固定 holdout 天区、同一有效帧池；PSF 仅用于 seeing 排序。每个历史 16
          帧组分成两个 8 帧组，显示还原后的 science FITS。
        </p>
        <div className="row">
          <label>
            <input
              type="checkbox"
              checked={linked}
              onChange={(e) => setLinked(e.target.checked)}
            />
            Coadd / prediction 联动显示
          </label>
          <label>
            <input
              type="checkbox"
              checked={navigate}
              onChange={(e) => setNavigate(e.target.checked)}
            />
            联动拖动与缩放
          </label>
        </div>
        <DisplayControls
          value={display}
          onChange={setDisplay}
          effectiveLimits={current?.limits}
          adjustmentBounds={current?.adjustmentBounds}
          fullRangeLimits={current?.bounds}
        />
      </section>
      <NavigationProvider scope={scope} enabled={navigate}>
        <DisplayLink.Provider
          value={{
            reference: "coadd",
            limits: current?.limits,
            report: receive,
          }}
        >
          <div className="image-grid">
            {item &&
              ["coadd", "prediction", "difference"].map((name) => (
                <ImagePanel
                  key={scope + name}
                  title={name === "difference" ? "Prediction − coadd" : name}
                  displayName={name}
                  resource={item.panels[name]}
                  display={display}
                  linked={linked && name !== "difference"}
                />
              ))}
          </div>
        </DisplayLink.Provider>
      </NavigationProvider>
      <details className="control-card">
        <summary>帧清单、权重与 seeing</summary>
        <pre>
          {JSON.stringify(
            {
              checkpoint: entry.checkpoint,
              recipe_sha256: entry.recipe.recipe_sha256,
              ...item,
            },
            null,
            2,
          )}
        </pre>
      </details>
    </>
  );
}
