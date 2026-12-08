import React, { useEffect, useState } from "react";
import { api } from "./transport";

export function TestReports({
  data,
  modelId,
  setModelId,
  route,
  navigate,
  changed,
}: any) {
  const [items, setItems] = useState<any[]>([]);
  const [total, setTotal] = useState(0);
  const [query, setQuery] = useState("");
  const [archived, setArchived] = useState(false);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editor, setEditor] = useState<any>(null);
  const [copied, setCopied] = useState("");
  const [history, setHistory] = useState<Record<string, any>>({});
  const modelMap = Object.fromEntries(data.models.map((m: any) => [m.id, m]));
  const ckpts = data.checkpoints
    .filter((c: any) => !modelId || c.model_id === modelId)
    .sort(
      (a: any, b: any) =>
        (modelMap[b.model_id]?.model_no || 0) -
          (modelMap[a.model_id]?.model_no || 0) || b.step - a.step,
    );
  const ckptLabel = (c: any) =>
    `#${modelMap[c.model_id]?.model_no} / step ${c.step?.toLocaleString()} · ${c.weights?.slice(0, 8) || c.id.slice(-8)}`;
  useEffect(() => {
    setOffset(0);
  }, [modelId, route.checkpoint, query, archived]);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    const path = route.id
      ? "/api/registry/reports/detail?id=" + encodeURIComponent(route.id)
      : "/api/registry/reports?" +
        new URLSearchParams({
          model_id: modelId,
          checkpoint_id: route.checkpoint,
          q: query,
          archived: String(archived),
          offset: String(offset),
          limit: "20",
        });
    api(path)
      .then((r: any) => {
        if (active) {
          setItems(route.id ? [r] : r.items);
          setTotal(route.id ? 1 : r.total);
          setHistory({});
        }
      })
      .catch((e) => {
        if (active) {
          setError(String(e));
          setItems([]);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    modelId,
    route.id,
    route.checkpoint,
    query,
    archived,
    offset,
    data.report_revision,
  ]);
  async function action(fn: () => Promise<any>) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  function newReport() {
    setEditor({
      title: "",
      description: "",
      tags: [],
      targets: route.checkpoint
        ? [{ checkpoint_id: route.checkpoint, role: "primary" }]
        : [],
      url: "",
      idempotency_key: "manual:" + crypto.randomUUID(),
    });
  }
  async function save() {
    const changes = {
      title: editor.title,
      description: editor.description,
      tags: editor.tags.filter((tag: string) => tag.trim()),
      targets: editor.targets.map((t: any) => ({
        checkpoint_id: t.checkpoint_id,
        role: t.role,
      })),
    };
    const report = editor.id
      ? await api("/api/registry/reports/update", {
          id: editor.id,
          expected_revision: editor.revision,
          changes,
        })
      : await api("/api/registry/reports", {
          spec: {
            ...changes,
            schema: "astro-viewer.report.v1",
            idempotency_key: editor.idempotency_key,
            source: { kind: "manual" },
            assets: [
              {
                id: "report",
                kind: "external",
                url: editor.url,
                label: "打开报告",
                primary: true,
              },
            ],
          },
        });
    setEditor(null);
    await changed();
    navigate({ ...route, id: report.id });
  }
  const targetText = (t: any) =>
    `#${t.model_no} / step ${t.step?.toLocaleString()}${t.role === "control" ? "（对照）" : ""}`;
  return (
    <section className="test-reports" aria-label="测试报告列表">
      <div className="control-card">
        <div className="row">
          <h2>测试报告</h2>
          <label>
            模型{" "}
            <select
              aria-label="Report model"
              value={modelId}
              onChange={(e) => {
                setModelId(e.target.value);
                navigate({ view: "reports", id: "", checkpoint: "" });
              }}
            >
              <option value="">全部模型</option>
              {data.models.map((m: any) => (
                <option key={m.id} value={m.id}>
                  #{m.model_no} · {m.title}
                </option>
              ))}
            </select>
          </label>
          <label>
            Checkpoint{" "}
            <select
              aria-label="Report checkpoint"
              value={route.checkpoint}
              onChange={(e) =>
                navigate({ ...route, id: "", checkpoint: e.target.value })
              }
            >
              <option value="">全部 checkpoint</option>
              {ckpts.map((c: any) => (
                <option key={c.id} value={c.id}>
                  {ckptLabel(c)}
                </option>
              ))}
            </select>
          </label>
          <input
            aria-label="搜索测试报告"
            placeholder="标题 / 说明 / 标签"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              navigate({ ...route, id: "" });
            }}
          />
          <label>
            <input
              type="checkbox"
              checked={archived}
              onChange={(e) => setArchived(e.target.checked)}
            />
            包含已归档
          </label>
          <button onClick={newReport}>添加报告链接</button>
          {route.id && (
            <button onClick={() => navigate({ ...route, id: "" })}>
              返回报告列表
            </button>
          )}
        </div>
        <p className="muted">
          实验报告按具体权重关联，可包含 PDF、图像、统计附件或外部网页。
        </p>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {editor && (
        <section className="control-card report-editor" aria-label="报告编辑">
          <h3>{editor.id ? "编辑报告" : "添加报告链接"}</h3>
          <label>
            标题
            <input
              aria-label="报告标题"
              value={editor.title}
              onChange={(e) => setEditor({ ...editor, title: e.target.value })}
              maxLength={200}
            />
          </label>
          <label>
            说明
            <input
              aria-label="报告说明"
              value={editor.description}
              onChange={(e) =>
                setEditor({ ...editor, description: e.target.value })
              }
              maxLength={4000}
            />
          </label>
          <label>
            标签（逗号分隔）
            <input
              aria-label="报告标签"
              value={editor.tags.join(", ")}
              onChange={(e) =>
                setEditor({
                  ...editor,
                  tags: e.target.value.split(/[,，]/).map((s) => s.trim()),
                })
              }
            />
          </label>
          {!editor.id && (
            <label>
              报告 URL
              <input
                aria-label="报告 URL"
                type="url"
                value={editor.url}
                onChange={(e) => setEditor({ ...editor, url: e.target.value })}
                placeholder="https://…"
              />
            </label>
          )}
          <label>
            添加关联{" "}
            <select
              aria-label="添加报告关联"
              value=""
              onChange={(e) => {
                if (e.target.value)
                  setEditor({
                    ...editor,
                    targets: [
                      ...editor.targets,
                      { checkpoint_id: e.target.value, role: "primary" },
                    ],
                  });
              }}
            >
              <option value="">选择 checkpoint</option>
              {data.checkpoints
                .filter(
                  (c: any) =>
                    !editor.targets.some((t: any) => t.checkpoint_id === c.id),
                )
                .map((c: any) => (
                  <option key={c.id} value={c.id}>
                    {ckptLabel(c)}
                  </option>
                ))}
            </select>
          </label>
          {editor.targets.map((t: any) => (
            <div className="row" key={t.checkpoint_id}>
              <span>
                {ckptLabel(
                  data.checkpoints.find((c: any) => c.id === t.checkpoint_id),
                )}
              </span>
              <select
                aria-label={`报告角色 ${t.checkpoint_id}`}
                value={t.role}
                onChange={(e) =>
                  setEditor({
                    ...editor,
                    targets: editor.targets.map((v: any) =>
                      v === t ? { ...t, role: e.target.value } : v,
                    ),
                  })
                }
              >
                <option value="primary">被测对象</option>
                <option value="control">对照</option>
              </select>
              <button
                onClick={() =>
                  setEditor({
                    ...editor,
                    targets: editor.targets.filter((v: any) => v !== t),
                  })
                }
              >
                解除关联
              </button>
            </div>
          ))}
          <div className="row">
            <button
              className="primary"
              disabled={busy || !editor.title.trim() || !editor.targets.length}
              onClick={() => action(save)}
            >
              保存报告
            </button>
            <button onClick={() => setEditor(null)}>取消</button>
          </div>
        </section>
      )}
      {loading ? (
        <p role="status">正在读取报告…</p>
      ) : (
        !items.length && <p>当前 checkpoint 尚无测试报告。</p>
      )}
      {!loading &&
        items.map((head) => {
          const doc = history[head.id] || head;
          return (
            <article
              className="chart-card report-card"
              key={head.id}
              data-report-id={head.id}
            >
              <div className="row">
                <h2>{doc.title}</h2>
                {head.archived && <span className="muted">已归档</span>}
                <span className="muted">
                  v{doc.revision} · {new Date(doc.updated_at).toLocaleString()}
                </span>
              </div>
              <div className="selection-tags">
                {doc.targets.map((t: any) => (
                  <span key={t.checkpoint_id}>{targetText(t)}</span>
                ))}
                {doc.tags.map((t: string) => (
                  <span key={t}>{t}</span>
                ))}
              </div>
              <p>{doc.description}</p>
              <div className="row report-assets">
                {doc.assets.map((a: any) => (
                  <a
                    key={a.id}
                    className={a.primary ? "report-primary" : ""}
                    href={a.href}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {a.label || a.id}
                    {a.kind === "external" ? " ↗" : ""}
                  </a>
                ))}
              </div>
              <div className="row report-actions">
                <button disabled={busy} onClick={() => setEditor({ ...head })}>
                  编辑
                </button>
                <button
                  disabled={busy}
                  onClick={() =>
                    action(async () => {
                      await api(
                        `/api/registry/reports/${head.archived ? "restore" : "archive"}`,
                        { id: head.id, expected_revision: head.revision },
                      );
                      await changed();
                    })
                  }
                >
                  {head.archived ? "恢复报告" : "归档"}
                </button>
                <button
                  onClick={() =>
                    action(async () => {
                      const t =
                        head.targets.find((t: any) => t.role === "primary") ||
                        head.targets[0];
                      const hash = new URLSearchParams({
                        tab: "library",
                        model: String(t.model_no),
                        step: String(t.step),
                        library_view: "reports",
                        report: head.id,
                        report_checkpoint: t.checkpoint_id,
                      });
                      await navigator.clipboard.writeText(
                        location.origin + location.pathname + "#" + hash,
                      );
                      setCopied(head.id);
                    })
                  }
                >
                  {copied === head.id ? "链接已复制" : "复制链接"}
                </button>
                <label>
                  版本{" "}
                  <select
                    aria-label={`报告版本 ${head.id}`}
                    value={doc.revision}
                    onChange={(e) =>
                      action(async () => {
                        const d = await api(
                          "/api/registry/reports/detail?" +
                            new URLSearchParams({
                              id: head.id,
                              revision: e.target.value,
                            }),
                        );
                        setHistory((old) => ({ ...old, [head.id]: d }));
                      })
                    }
                  >
                    {head.versions.map((v: number) => (
                      <option key={v} value={v}>
                        v{v}
                        {v === head.revision ? "（当前）" : ""}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <details>
                <summary>实验参数与来源</summary>
                <pre>
                  {JSON.stringify(
                    {
                      source: doc.source,
                      metadata: doc.metadata,
                      checkpoints: doc.targets.map((t: any) => ({ ...t })),
                    },
                    null,
                    2,
                  )}
                </pre>
              </details>
            </article>
          );
        })}
      {!route.id && total > 20 && (
        <div className="row">
          <button
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - 20))}
          >
            上一页
          </button>
          <span>
            {offset + 1}–{Math.min(offset + 20, total)} / {total}
          </span>
          <button
            disabled={offset + 20 >= total}
            onClick={() => setOffset(offset + 20)}
          >
            下一页
          </button>
        </div>
      )}
    </section>
  );
}
