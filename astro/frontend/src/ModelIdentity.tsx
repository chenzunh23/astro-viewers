import React, { useState } from "react";
import { api } from "./transport";
import {
  modelSubtitle,
  trainingTypes,
  toggleModelFilter,
} from "./model-navigation";

export function ModelFilters({ models, filters, change }: any) {
  const fields = [
    ["modelFamily", "模型大类"],
    ["trainingDomain", "数据体系"],
    ["trainingScope", "训练波段"],
    ["training_type", "训练类型"],
    ["parent_model_no", "来源模型"],
    ["parent_step", "初始化 step"],
  ];
  const title = (key: string, value: string) =>
    key === "training_type"
      ? trainingTypes[value] || value
      : key === "parent_model_no"
        ? `#${value}`
        : value;
  return (
    <div className="model-facets">
      {fields.map(([key, label]) => (
        <details key={key}>
          <summary>
            {label}
            {filters[key]?.length ? ` · ${filters[key].length}` : ""}
          </summary>
          <div className="facet-options">
            {[
              ...new Set(
                models
                  .map((m: any) => m[key])
                  .filter((v: any) => v != null && v !== "")
                  .map(String),
              ),
            ]
              .sort()
              .map((value: any) => (
                <label key={value}>
                  <input
                    type="checkbox"
                    checked={(filters[key] || []).includes(value)}
                    onChange={() =>
                      change(toggleModelFilter(filters, key, value))
                    }
                  />
                  {title(key, value)}
                </label>
              ))}
          </div>
        </details>
      ))}
      <div className="active-filters">
        {Object.entries(filters).flatMap(([key, values]: any) =>
          values.map((v: string) => (
            <button
              key={key + v}
              onClick={() => change(toggleModelFilter(filters, key, v))}
            >
              {title(key, v)} ×
            </button>
          )),
        )}
        {Object.values(filters).some((v: any) => v.length) && (
          <button onClick={() => change({})}>清除全部</button>
        )}
      </div>
    </div>
  );
}

const states: any = {
  RUNNING: "训练中",
  FINISHED: "已完成",
  CRASHED: "异常",
  ABORTED: "已中止",
  OFFLINE: "离线",
  UNKNOWN: "状态未同步",
};
export function TrainingLinks({ model, compact = false }: any) {
  const runs = model.training_runs || [];
  if (!runs.length)
    return compact ? null : (
      <p className="muted">未发现已登记训练的 SwanLab 链接。</p>
    );
  const rows = compact ? runs.slice(-1) : runs;
  return (
    <div className="training-links">
      {rows.map((run: any) => (
        <div key={run.run_id}>
          <a href={run.url} target="_blank" rel="noreferrer">
            {compact ? "查看训练 ↗" : `${run.run_id} ↗`}
          </a>
          <span className="training-status">
            {states[run.state] || "状态未知"}
            {run.sync_error ? " · 同步暂不可用" : ""}
          </span>
          {!compact && (
            <small>
              来源 SwanLab ·{" "}
              {run.checked_at
                ? `最近同步 ${new Date(run.checked_at).toLocaleString()}`
                : "等待同步"}
            </small>
          )}
        </div>
      ))}
    </div>
  );
}

export function ModelIdentity({ model, models, select, changed }: any) {
  const [editing, setEditing] = useState(false),
    [name, setName] = useState(modelSubtitle(model)),
    [error, setError] = useState("");
  const children = models.filter(
    (m: any) => m.parent_model_no === model.model_no,
  );
  async function save() {
    try {
      await api("/api/models/rename", {
        model_no: model.model_no,
        name,
        expected_revision: model.revision || 0,
      });
      setEditing(false);
      changed();
    } catch (e) {
      setError(String(e));
    }
  }
  return (
    <section className="control-card model-identity">
      <div className="row">
        <h2>
          #{model.model_no || model.added_seq} · {model.title}
        </h2>
        <span className="type-badge">
          {trainingTypes[model.training_type] || "类型未登记"}
        </span>
        <button
          onClick={() => {
            setName(modelSubtitle(model));
            setEditing(!editing);
          }}
        >
          修改简称
        </button>
      </div>
      {editing ? (
        <div className="row">
          <input
            aria-label="实验简称"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <button onClick={save}>保存简称</button>
          <button onClick={() => setEditing(false)}>取消</button>
        </div>
      ) : (
        <p>{modelSubtitle(model)}</p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {model.parent_model_no ? (
        <p>
          初始化来源：
          <button
            onClick={() => select(model.parent_model_id, model.parent_step)}
          >
            #{model.parent_model_no} / step{" "}
            {model.parent_step?.toLocaleString()}
          </button>
          {model.root_model_no &&
            model.root_model_no !== model.parent_model_no && (
              <span> · 最初基模 #{model.root_model_no}</span>
            )}
        </p>
      ) : model.parent_checkpoint_path ? (
        <p>外部初始化权重（模型引用待核验）</p>
      ) : null}
      {model.parent_checkpoint_path && (
        <details>
          <summary>初始化权重与来源证据</summary>
          <pre>
            {JSON.stringify(
              {
                path: model.parent_checkpoint_path,
                sha256: model.parent_checkpoint_sha256,
                checkpoint_id: model.parent_checkpoint_id,
                evidence: model.parent_evidence,
              },
              null,
              2,
            )}
          </pre>
        </details>
      )}
      <p>
        已收录评测 checkpoint：{model.checkpointCount} · 已评测至{" "}
        {model.evaluated_step != null
          ? `step ${model.evaluated_step.toLocaleString()}`
          : "暂无评测"}
      </p>
      {!!children.length && (
        <div className="descendants">
          <strong>衍生微调</strong>
          {children.map((m: any) => (
            <button key={m.id} onClick={() => select(m.id)}>
              #{m.model_no} · {modelSubtitle(m)}（来源 step{m.parent_step}）
            </button>
          ))}
        </div>
      )}
      <TrainingLinks model={model} />
      {!!model.segments?.length && (
        <details>
          <summary>续训阶段与配置变化</summary>
          {model.segments.map((segment: any) => (
            <div key={segment.model_id}>
              <p>
                从 step {segment.transition_step.toLocaleString()} 接续 · 原 #
                {segment.model_no} · {segment.label}
              </p>
              <pre>{JSON.stringify(segment.training, null, 2)}</pre>
            </div>
          ))}
        </details>
      )}
      <details>
        <summary>完整训练配置与原始名称</summary>
        <pre>
          {JSON.stringify(
            { original_label: model.originalLabel, training: model.training },
            null,
            2,
          )}
        </pre>
      </details>
    </section>
  );
}
