import React, { useEffect, useState } from "react";
import { api } from "./transport";
import { ModelIdentity } from "./ModelIdentity";
import { SavedComparisons } from "./Comparisons";
import { matchesModelFilters, modelSubtitle } from "./model-navigation";
import { TestReports } from "./TestReports";

export function useRegistry() {
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const update = async () => {
      try {
        const next = await api("/api/registry/overview");
        if (active && next.enabled !== false) {
          setData(next);
          setError("");
        }
      } catch (e) {
        if (active) setError(String(e));
      }
    };
    update();
    const timer = setInterval(update, 15000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);
  const setTags = (id: string, tags: string[]) =>
    setData((old: any) => ({
      ...old,
      model_tags: { ...old.model_tags, [id]: tags },
    }));
  const refresh = async () => setData(await api("/api/registry/overview"));
  return { data, error, setTags, refresh };
}

export function RegistryLibrary({
  data,
  modelId,
  setModelId,
  open,
  filters = {},
  focusStep,
  comparisons,
  editComparison,
  openComparison,
  changed,
  reportRoute,
  setReportRoute,
}: any) {
  const view = reportRoute.view;
  const setView = (view: string) =>
    setReportRoute({ view, id: "", checkpoint: "" });
  const [dataset, setDataset] = useState("");
  const [query, setQuery] = useState("");
  const [scope, setScope] = useState("formal");
  const [allSteps, setAllSteps] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [suggested, setSuggested] = useState<any>(null);
  const [suggestionQuery, setSuggestionQuery] = useState<string[] | null>(null);
  const [finding, setFinding] = useState(false);
  const [profiles, setProfiles] = useState(false);
  const [follow, setFollow] = useState(false);
  const [name, setName] = useState("模型对照");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [detail, setDetail] = useState<any>(null);
  const resultMap = Object.fromEntries(data.results.map((r: any) => [r.id, r]));
  const modelMap = Object.fromEntries(data.models.map((r: any) => [r.id, r]));
  const caseMap = Object.fromEntries(
    data.test_cases.map((r: any) => [r.id, r]),
  );
  const toggle = (id: string) =>
    setSelected((x) =>
      x.includes(id) ? x.filter((y) => y !== id) : [...x, id],
    );
  useEffect(() => {
    setSuggested(null);
    setFinding(false);
    if (!suggestionQuery?.length) return;
    let active = true;
    setFinding(true);
    setError("");
    api("/api/registry/suggestions", { result_ids: suggestionQuery })
      .then((value) => {
        if (active) setSuggested(value);
      })
      .catch((e) => {
        if (active) setError(String(e));
      })
      .finally(() => {
        if (active) setFinding(false);
      });
    return () => {
      active = false;
    };
  }, [suggestionQuery]);
  useEffect(() => {
    setQuery(focusStep == null ? "" : String(focusStep));
  }, [modelId, focusStep]);
  const candidates = data.results.filter(
    (r: any) =>
      (!modelId || r.model_id === modelId) &&
      matchesModelFilters(modelMap[r.model_id], filters) &&
      (!dataset || caseMap[r.case_id]?.dataset_id === dataset) &&
      (!scope || r.scope === scope) &&
      [
        `#${modelMap[r.model_id]?.model_no}`,
        r.label,
        r.step,
        r.route,
        r.band,
        caseMap[r.case_id]?.label,
      ]
        .join(" ")
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  const columns = [
    ...new Set(candidates.map((r: any) => r.case_id)),
  ] as string[];
  const groups: any[] = [];
  for (const r of candidates) {
    const key = r.checkpoint_id || r.model_id;
    let g = groups.find((x) => x.key === key);
    if (!g) {
      g = { key, model: r.model_id, step: r.step, date: r.date, results: [] };
      groups.push(g);
    }
    g.results.push(r);
  }
  for (const c of data.checkpoints) {
    if (!(data.report_counts?.[c.id] > 0) || groups.some((g) => g.key === c.id))
      continue;
    if (modelId && c.model_id !== modelId) continue;
    if (!matchesModelFilters(modelMap[c.model_id], filters)) continue;
    if (
      ![
        `#${modelMap[c.model_id]?.model_no}`,
        c.step,
        modelMap[c.model_id]?.title,
      ]
        .join(" ")
        .toLowerCase()
        .includes(query.toLowerCase())
    )
      continue;
    groups.push({ key: c.id, model: c.model_id, step: c.step, results: [] });
  }
  groups.sort(
    (a, b) =>
      (modelMap[b.model]?.model_no || 0) - (modelMap[a.model]?.model_no || 0) ||
      (b.step ?? -1) - (a.step ?? -1),
  );
  const rows = allSteps ? groups : groups.slice(0, 20);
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
  async function compare(
    ids: string[],
    title = name,
    allow = profiles,
    latest = follow,
  ) {
    const doc = await api("/api/comparisons/save", {
      result_ids: ids,
      name:
        title === "模型对照"
          ? [
              ...new Set(
                ids.map(
                  (id) =>
                    `#${modelMap[resultMap[id]?.model_id]?.model_no || "?"}`,
                ),
              ),
            ].join(" vs ") + " · 模型对照"
          : title,
      allow_profiles: allow,
      follow_latest: latest,
    });
    await comparisons.refresh();
    await openComparison(doc);
  }
  const label = (r: any) =>
    `#${modelMap[r.model_id]?.model_no} · ${modelMap[r.model_id] ? modelSubtitle(modelMap[r.model_id]) : r.label}${r.step != null ? " · step " + r.step : ""} · K=${r.k} ${r.route}`;
  return (
    <div className="registry-library">
      <div className="row registry-tabs">
        {[
          ["matrix", "模型 / Checkpoint"],
          ["reports", "测试报告"],
          ["saved", "已保存比较"],
          ["runs", "注册与更新"],
        ].map(([id, title]) => (
          <button
            className={view === id ? "selected" : ""}
            key={id}
            onClick={() => setView(id)}
          >
            {title}
          </button>
        ))}
        <small>
          {data.models.length} models · {data.checkpoints.length} checkpoints ·{" "}
          {data.results.length} results
        </small>
      </div>
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {view === "matrix" && (
        <>
          <section className="control-card">
            <div className="row">
              <label>
                模型{" "}
                <select
                  aria-label="Registry model"
                  value={modelId}
                  onChange={(e) => setModelId(e.target.value)}
                >
                  <option value="">全部模型</option>
                  {data.models
                    .filter((m: any) => matchesModelFilters(m, filters))
                    .map((m: any) => (
                      <option key={m.id} value={m.id}>
                        #{m.model_no} · {m.title} · {modelSubtitle(m)}
                      </option>
                    ))}
                </select>
              </label>
              <label>
                测试数据{" "}
                <select
                  aria-label="Registry dataset"
                  value={dataset}
                  onChange={(e) => setDataset(e.target.value)}
                >
                  <option value="">全部测试数据</option>
                  {data.datasets.map((d: any) => (
                    <option key={d.id} value={d.id}>
                      {d.label}
                      {!d.verified ? " · 待核验" : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                范围{" "}
                <select
                  value={scope}
                  onChange={(e) => setScope(e.target.value)}
                >
                  <option value="formal">正式评测</option>
                  <option value="preflight">预检 subset</option>
                  <option value="">含历史待核验</option>
                </select>
              </label>
              <input
                aria-label="Search registry"
                placeholder="step / band / 路由…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
          </section>
          {modelId && modelMap[modelId] && (
            <ModelIdentity
              key={modelId}
              model={modelMap[modelId]}
              models={data.models}
              select={setModelId}
              changed={changed}
            />
          )}
          <section className="chart-card registry-matrix">
            <div className="row">
              <h2>Checkpoint × 测试条件</h2>
              <label>
                <input
                  type="checkbox"
                  checked={allSteps}
                  onChange={(e) => setAllSteps(e.target.checked)}
                />
                显示全部 {groups.length} 个 checkpoint
              </label>
            </div>
            <p className="muted">
              每格可包含 direct / coadd→8
              或不同评测参数；勾选结果后组成比较。默认按模型编号和 step
              倒序展示前 20 个 checkpoint。
            </p>
            <div className="matrix-scroll">
              <table>
                <thead>
                  <tr>
                    <th>模型 / checkpoint</th>
                    {columns.map((c) => (
                      <th key={c}>
                        {caseMap[c]?.label}
                        <small>{c.slice(-8)}</small>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((g) => (
                    <tr key={g.key}>
                      <th>
                        #{modelMap[g.model]?.model_no} ·{" "}
                        {modelMap[g.model]?.title}
                        <br />
                        {modelMap[g.model]
                          ? modelSubtitle(modelMap[g.model])
                          : g.model}
                        <strong>
                          {g.step != null ? "step " + g.step : "固定 baseline"}
                        </strong>
                        <small>{g.date || "日期未记录"}</small>
                        {data.report_counts?.[g.key] > 0 && (
                          <button
                            className="report-badge"
                            aria-label={`测试报告 #${modelMap[g.model]?.model_no} step ${g.step}`}
                            onClick={() =>
                              setReportRoute({
                                view: "reports",
                                id: "",
                                checkpoint: g.key,
                              })
                            }
                          >
                            测试报告 · {data.report_counts[g.key]}
                          </button>
                        )}
                        {!g.results.length && (
                          <small>已有测试报告；当前筛选无标准评测</small>
                        )}
                      </th>
                      {columns.map((c) => (
                        <td key={c}>
                          {g.results
                            .filter((r: any) => r.case_id === c)
                            .map((r: any) => (
                              <div className="result-option" key={r.id}>
                                <label>
                                  <input
                                    type="checkbox"
                                    aria-label={`Select ${r.id}`}
                                    checked={selected.includes(r.id)}
                                    onChange={() => toggle(r.id)}
                                  />
                                  <span>
                                    {r.route}
                                    {!!r.sampling_warnings?.length && (
                                      <small className="sampling-warning-label">
                                        错误的抽样分布结果
                                      </small>
                                    )}
                                    <small>
                                      {r.groups?.toLocaleString() || "?"} 组 ·
                                      SEP {r.evaluation_id.slice(-6)}
                                    </small>
                                    {r.photometry_policy_results && (
                                      <small>4 种测光方式 · 绘图区可切换</small>
                                    )}
                                    <small>
                                      {r.components.mock === "ready"
                                        ? "数值小图 ✓"
                                        : "数值小图 —"}{" "}
                                      ·{" "}
                                      {r.components.fullfield === "ready"
                                        ? "FITS ✓"
                                        : "FITS 待接入"}
                                      {!r.verified ? " · 身份待核验" : ""}
                                    </small>
                                  </span>
                                </label>
                                <button
                                  title="结果身份与测试配置"
                                  onClick={() =>
                                    action(async () =>
                                      setDetail(
                                        await api(
                                          "/api/registry/result?id=" +
                                            encodeURIComponent(r.id),
                                        ),
                                      ),
                                    )
                                  }
                                >
                                  配置
                                </button>
                              </div>
                            ))}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!rows.length && <p>此筛选下没有已完成的结果。</p>}
          </section>
        </>
      )}
      {view === "saved" && (
        <section className="chart-card saved-comparisons">
          <h2>已保存比较</h2>
          <SavedComparisons
            items={comparisons.items}
            open={openComparison}
            edit={editComparison}
            refresh={comparisons.refresh}
          />
        </section>
      )}
      {view === "reports" && (
        <TestReports
          data={data}
          modelId={modelId}
          setModelId={setModelId}
          route={reportRoute}
          navigate={setReportRoute}
          changed={changed}
        />
      )}
      {view === "runs" && (
        <section className="chart-card">
          <h2>已注册训练</h2>
          <p>
            只检查以下显式登记的 runs，每 60
            秒增量更新。注册和刷新不会运行推理或 SEP。
          </p>
          {data.registrations.map((r: any) => (
            <article className="registration" key={r.id}>
              <div className="row">
                <strong>{modelMap[r.model_id]?.label}</strong>
                <span>{r.paused ? "暂停自动收录" : "自动收录"}</span>
                <button
                  disabled={busy}
                  onClick={() =>
                    action(() =>
                      api("/api/registry/pause", {
                        id: r.id,
                        version: r.version,
                        paused: !r.paused,
                      }),
                    )
                  }
                >
                  {r.paused ? "恢复" : "暂停"}
                </button>
                <button
                  disabled={busy}
                  onClick={() =>
                    action(() => api("/api/registry/refresh", { id: r.id }))
                  }
                >
                  立即检查
                </button>
              </div>
              <small>
                最近检查：{r.last_check || "等待首次扫描"} · version {r.version}
              </small>
              <details>
                <summary>
                  {r.run_ids.length} runs · {r.lanes.join(" / ")}
                </summary>
                <pre>{JSON.stringify(r, null, 2)}</pre>
              </details>
              {r.last_error && (
                <p className="error">
                  {r.last_error.length} 项待处理，展开查看原因。
                </p>
              )}
            </article>
          ))}
          <pre>
            PYTHONPATH=src /home/zc/workspace/.venv/bin/python -m
            astro_viewer.registry register --spec registration.json --dry-run
          </pre>
        </section>
      )}
      {selected.length > 0 && (
        <section className="comparison-tray control-card">
          <div className="row">
            <h2>比较篮 · {selected.length} / 32</h2>
            <button
              onClick={() => {
                setSelected([]);
                setSuggested(null);
                setSuggestionQuery(null);
              }}
            >
              清空
            </button>
            <button
              disabled={busy || finding}
              onClick={() => setSuggestionQuery([...selected])}
            >
              查找可复用 baseline / 微调来源
            </button>
          </div>
          <div className="selection-tags">
            {selected.map((id) => (
              <button key={id} onClick={() => toggle(id)}>
                {label(resultMap[id])} ×
              </button>
            ))}
          </div>
          {finding && (
            <p className="muted" role="status">
              正在查找可复用结果…
            </p>
          )}
          {!!suggested?.upstream?.length && (
            <div className="upstream-suggestions">
              <div className="row">
                <h3>微调来源</h3>
                <button
                  disabled={
                    !suggested.upstream.some((u: any) =>
                      u.result_ids.some((id: string) => !selected.includes(id)),
                    ) ||
                    new Set([
                      ...selected,
                      ...suggested.upstream.flatMap((u: any) => u.result_ids),
                    ]).size > 32
                  }
                  onClick={() =>
                    setSelected((old) => [
                      ...new Set<string>([
                        ...old,
                        ...suggested.upstream.flatMap((u: any) => u.result_ids),
                      ]),
                    ])
                  }
                >
                  添加全部可用来源
                </button>
              </div>
              {suggested.upstream.map((u: any, i: number) => (
                <div key={i} className="upstream-option">
                  <p>
                    {(u.model_nos || [u.model_no])
                      .map((n: number) => `#${n}`)
                      .join("、")}{" "}
                    →{" "}
                    {u.parent_model_no ? `#${u.parent_model_no}` : "来源待核验"}
                    {u.parent_step != null
                      ? ` / step ${u.parent_step.toLocaleString()}`
                      : ""}{" "}
                    · K={u.k} · {u.route} · SEP {u.evaluation_id.slice(-6)}
                  </p>
                  <small>{caseMap[u.case_id]?.label}</small>
                  {u.result_ids.map((id: string) => (
                    <button
                      key={id}
                      disabled={selected.includes(id) || selected.length >= 32}
                      onClick={() => toggle(id)}
                    >
                      {selected.includes(id) ? "已加入" : "＋ 添加来源"} ·{" "}
                      {label(resultMap[id])}
                    </button>
                  ))}
                  {u.status !== "ready" && (
                    <p className="muted">
                      {
                        (
                          {
                            unverified_result:
                              "当前结果身份待核验，暂不能匹配来源评测。",
                            unresolved_parent:
                              "初始化权重已有记录，来源模型尚未核验。",
                            unresolved_checkpoint:
                              "上游已登记，但初始化 checkpoint 尚无唯一的已收录对应项。",
                            missing_evaluation:
                              "来源 checkpoint 尚无相同测试集、K、推理路径和 SEP 配置的可用评测。",
                          } as Record<string, string>
                        )[u.status]
                      }
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
          {!!suggested?.baseline_ids?.length && <h3>可复用 baseline</h3>}
          {(suggested?.baseline_ids || [])
            .filter((id: string) => !selected.includes(id))
            .map((id: string) => (
              <button
                key={id}
                disabled={selected.length >= 32}
                onClick={() => toggle(id)}
              >
                ＋ {label(resultMap[id])} · SEP{" "}
                {resultMap[id].evaluation_id.slice(-6)}
              </button>
            ))}
          {suggested &&
            !suggested.upstream.length &&
            !suggested.baseline_ids.length && (
              <p className="muted">
                未找到可复用 baseline 或已登记的微调来源。
              </p>
            )}
          <div className="row">
            <input
              aria-label="Comparison name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <label>
              <input
                type="checkbox"
                checked={profiles}
                onChange={(e) => setProfiles(e.target.checked)}
              />
              叠加不同评测配置（标签区分）
            </label>
            <label>
              <input
                type="checkbox"
                checked={follow}
                onChange={(e) => setFollow(e.target.checked)}
              />
              跟随最新完整 checkpoint
            </label>
            <button
              className="primary"
              disabled={busy || selected.length > 32}
              onClick={() => action(() => compare(selected))}
            >
              保存并打开比较
            </button>
          </div>
          <small>
            不同测试数据始终分面显示。默认固定当前
            checkpoint；跟随最新仅在相同模型策略、数据与测试配置内更新。
          </small>
        </section>
      )}
      {detail && (
        <div
          className="registry-detail"
          role="dialog"
          aria-label="Result details"
        >
          <button onClick={() => setDetail(null)}>关闭</button>
          <h2>{label(detail)}</h2>
          <pre>
            {JSON.stringify(
              {
                result: detail,
                test_case: caseMap[detail.case_id],
                profiles: data.profiles.filter((p: any) =>
                  [detail.inference_id, detail.evaluation_id].includes(p.id),
                ),
              },
              null,
              2,
            )}
          </pre>
        </div>
      )}
    </div>
  );
}
