import { useEffect, useState } from "react";
import { viewerUrl } from "./transport";

export function SamConfig({ current }: { current: any }) {
  const [configs, setConfigs] = useState<Record<string, any>>({});
  useEffect(() => {
    if (current.comparison) return;
    fetch(viewerUrl("/sam-config/experiments.json"))
      .then((response) => response.json())
      .then(setConfigs)
      .catch(() => {});
  }, [current.comparison]);
  if (current.comparison) return null;
  return (
    <details className="control-card">
      <summary>SAM 配置（地基与天基） · 当前：{current.label}</summary>
      <div className="image-grid">
        {(Object.keys(configs).length ? Object.values(configs) : [current]).map((config) => (
          <article key={config.label}>
            <h3>{config.label}</h3>
            <p>{config.model} · {config.checkpoint_available ? "原权重可用" : "原权重文件缺失"}</p>
            <p><code style={{ overflowWrap: "anywhere" }}>{config.checkpoint}</code></p>
            <p>{config.scaling_summary}</p>
            <strong>原 server 推理配置</strong>
            <dl>
              {Object.entries(config.inference).map(([key, value]) => (
                <div key={key}><dt><code>{key}</code></dt><dd>{String(value)}</dd></div>
              ))}
            </dl>
            <strong>已核实的训练设置</strong>
            <pre>{JSON.stringify(config.training, null, 2)}</pre>
            {config.training_source && <small>{config.training_source}</small>}
            {config.config_url && <a href={viewerUrl(config.config_url)} target="_blank" rel="noreferrer">完整训练 run_config.json</a>}
          </article>
        ))}
      </div>
    </details>
  );
}
