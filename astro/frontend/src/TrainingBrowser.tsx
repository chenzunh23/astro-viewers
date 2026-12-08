import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./transport";
import {
  DisplayControls,
  DisplayLink,
  ImagePanel,
  initialDisplay,
} from "./ImagePanel";
import { NavigationProvider } from "./NavigationLink";

const scopes: Record<string, string> = {
  crop_frame: "当前裁块 · 此帧",
  crop_all: "当前裁块 · 全部帧",
  frame: "整幅图像 · 此帧",
};
const reasons: Record<string, string> = {
  unspecified: "待判断",
  bright_structure: "强亮源 / 光晕",
  stripe: "条带 / 梯度",
  outlier: "异常亮点 / 坏像素",
  coverage: "覆盖不足",
  other: "其他",
};
export function TrainingBrowser() {
  const initial = useRef(new URLSearchParams(location.hash.slice(1))).current;
  const [datasets, setDatasets] = useState<any[]>([]);
  const [dataset, setDataset] = useState(initial.get("dataset") || "");
  const [sample, setSample] = useState(Number(initial.get("sample") || 0));
  const [frame, setFrame] = useState(Number(initial.get("frame") || 0));
  const [band, setBand] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [offset, setOffset] = useState(Math.floor(sample / 80) * 80);
  const [page, setPage] = useState<any>(null);
  const [view, setView] = useState<any>(null);
  const [revision, setRevision] = useState(0);
  const [full, setFull] = useState(false);
  const [scope, setScope] = useState("crop_frame");
  const [reason, setReason] = useState("unspecified");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [linked, setLinked] = useState(false);
  const [navigationLinked, setNavigationLinked] = useState(true);
  const [display, setDisplay] = useState(initialDisplay);
  const [report, setReport] = useState<any>(null);
  const key = `${dataset}:${sample}:${frame}:${full}`;
  const ready = view?.key === key;
  const d = datasets.find((d) => d.id === dataset);
  const marks = ready ? view.annotations : [];
  const current = marks.find(
    (a: any) =>
      a.scope === scope && (scope === "crop_all" || a.frame_index === frame),
  );
  const active = marks.filter((a: any) => a.active);
  const onReport = useCallback(
    (limits: number[], bounds: number[], adjustmentBounds: number[]) => {
      setReport({ limits, bounds, adjustmentBounds });
    },
    [],
  );

  useEffect(() => {
    let live = true;
    api("/api/training/datasets")
      .then((v) => {
        if (!live) return;
        setDatasets(v.datasets);
        setDataset(
          (old) =>
            old ||
            v.datasets.find((d: any) => d.id.includes("red"))?.id ||
            v.datasets[0]?.id ||
            "",
        );
      })
      .catch((e) => live && setError(String(e)));
    return () => {
      live = false;
    };
  }, [revision]);
  useEffect(() => {
    if (!dataset) return;
    const state = new URLSearchParams(location.hash.slice(1));
    state.set("view", "training");
    state.set("dataset", dataset);
    state.set("sample", String(sample));
    state.set("frame", String(frame));
    history.replaceState(null, "", "#" + state);
  }, [dataset, sample, frame]);
  useEffect(() => {
    const navigate = () => {
      const p = new URLSearchParams(location.hash.slice(1));
      if (p.get("view") !== "training") return;
      if (p.get("dataset")) setDataset(p.get("dataset")!);
      setSample(Number(p.get("sample") || 0));
      setFrame(Number(p.get("frame") || 0));
      setOffset(Math.floor(Number(p.get("sample") || 0) / 80) * 80);
    };
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  useEffect(() => {
    if (!dataset) return;
    let live = true;
    setPage(null);
    const timer = setTimeout(
      () =>
        api(
          "/api/training/samples?" +
            new URLSearchParams({
              dataset,
              band,
              q: query,
              status,
              offset: String(offset),
            }),
        )
          .then((v) => live && setPage(v))
          .catch((e) => live && setError(String(e))),
      120,
    );
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [dataset, band, query, status, offset, revision]);
  useEffect(() => {
    if (!dataset) return;
    let live = true;
    setError("");
    api(
      "/api/training/view?" +
        new URLSearchParams({
          dataset,
          sample: String(sample),
          frame: String(frame),
          full: String(full),
        }),
    )
      .then((v) => live && setView({ ...v, key }))
      .catch((e) => live && setError(String(e)));
    return () => {
      live = false;
    };
  }, [key, revision]);
  useEffect(() => {
    setReason(current?.reason || "unspecified");
    setNote(current?.note || "");
  }, [key, scope, current?.version]);

  async function save(active: boolean, record = current) {
    if (!ready || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api("/api/training/mark", {
        dataset,
        sample,
        revision: view.revision,
        scope: record?.scope || scope,
        frame: record ? record.frame_index : frame,
        expected_version: record?.version || 0,
        active,
        reason: record && record !== current ? record.reason : reason,
        note: record && record !== current ? record.note : note,
      });
      setNotice(
        active
          ? "标记已保存到服务器，可在“已标记”中查看。"
          : "标记已撤销，修改历史仍保留。",
      );
      setRevision((v) => v + 1);
    } catch (e) {
      setError(String(e));
      setRevision((v) => v + 1);
    } finally {
      setBusy(false);
    }
  }
  function selectSample(value: number) {
    setSample(value);
    setFrame(0);
    setNotice("");
  }
  const panel = (name: string, title: string, crop = false) =>
    ready && (
      <ImagePanel
        key={name}
        resource={view.resources[name]}
        displayName={name}
        title={title}
        display={display}
        linked={linked && crop}
        highlightBox={
          name === "context"
            ? [
                view.bbox_xywh[0] - view.context_bbox_xywh[0],
                view.bbox_xywh[1] - view.context_bbox_xywh[1],
                128,
                128,
              ]
            : name === "full"
              ? view.bbox_xywh
              : undefined
        }
      />
    );
  const position = page?.rows.findIndex((r: any) => r.sample === sample) ?? -1;

  return (
    <NavigationProvider
      scope={`${dataset}:${sample}`}
      enabled={navigationLinked}
    >
      <div className="training-browser" data-ready={ready ? "true" : "false"}>
        {error && (
          <div className="error" role="alert">
            {error}
          </div>
        )}
        {notice && (
          <div className="notice" role="status">
            {notice}
          </div>
        )}
        <fieldset disabled={busy} className="training-controls control-card">
          <div className="row">
            <label>
              训练集{" "}
              <select
                aria-label="训练集"
                value={dataset}
                onChange={(e) => {
                  setDataset(e.target.value);
                  setBand("");
                  setQuery("");
                  setStatus("all");
                  setOffset(0);
                  selectSample(0);
                }}
              >
                {datasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Band{" "}
              <select
                aria-label="训练波段"
                value={band}
                onChange={(e) => {
                  setBand(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="">全部</option>
                {d?.bands.map((b: string) => (
                  <option key={b}>{b}</option>
                ))}
              </select>
            </label>
            <label>
              状态{" "}
              <select
                aria-label="复核筛选"
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setOffset(0);
                }}
              >
                <option value="all">全部裁块</option>
                <option value="marked">已标记</option>
                <option value="unmarked">未标记</option>
                <option value="hints">已有诊断线索</option>
              </select>
            </label>
            <input
              aria-label="搜索训练位置"
              placeholder="搜索 band / pointing / x、y…"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setOffset(0);
              }}
            />
          </div>
          <div className="row">
            <span>
              {d?.stacks ?? "…"} 组 TIFF · {d?.samples ?? "…"} 个空间裁块 ·{" "}
              {d?.marked ?? 0} 条有效标记
            </span>
            <button onClick={() => setRevision((v) => v + 1)}>刷新标记</button>
            <button
              disabled={!dataset}
              onClick={async () => {
                try {
                  const data = await api(
                    "/api/training/export?dataset=" +
                      encodeURIComponent(dataset),
                  );
                  const url = URL.createObjectURL(
                    new Blob([JSON.stringify(data, null, 2)], {
                      type: "application/json",
                    }),
                  );
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = `${dataset}-review.json`;
                  a.click();
                  setTimeout(() => URL.revokeObjectURL(url), 1000);
                } catch (e) {
                  setError(String(e));
                }
              }}
            >
              导出标记 JSON
            </button>
          </div>
          <p className="muted">
            查看原始 TIFF 数值，未增加注入、归一化或
            clipping。标记用于后续清洗复核，不直接删除数据或改变正在运行的训练。
          </p>
        </fieldset>
        <div className="training-layout">
          <section className="training-samples" aria-label="训练裁块列表">
            <div className="row">
              <button
                disabled={busy || offset === 0}
                onClick={() => setOffset(Math.max(0, offset - 80))}
              >
                上一页
              </button>
              <span>
                {page
                  ? `${offset + (page.rows.length ? 1 : 0)}–${offset + page.rows.length} / ${page.total}`
                  : "读取中…"}
              </span>
              <button
                disabled={busy || !page || offset + 80 >= page.total}
                onClick={() => setOffset(offset + 80)}
              >
                下一页
              </button>
            </div>
            <div className="training-sample-list">
              {page?.rows.map((r: any) => (
                <button
                  key={r.sample}
                  disabled={busy}
                  className={
                    r.sample === sample ? "experiment active" : "experiment"
                  }
                  onClick={() => selectSample(r.sample)}
                >
                  <strong>
                    {r.band} · x={r.x}, y={r.y}
                  </strong>
                  <small>{r.name.split("__")[0]}</small>
                  <small>
                    {r.frames} 帧{r.marked ? ` · ⚑ ${r.marked} 条标记` : ""}
                    {r.hint ? " · 已有诊断线索" : ""}
                  </small>
                </button>
              ))}
              {page?.total === 0 && <p>没有匹配的裁块。</p>}
            </div>
          </section>
          <section className="training-detail" aria-busy={!ready}>
            {!ready ? (
              <p>正在读取训练帧…</p>
            ) : (
              <>
                <fieldset disabled={busy} className="control-card">
                  <h2>{view.stack}</h2>
                  <p>
                    裁块 x={view.bbox_xywh[0]}, y={view.bbox_xywh[1]} · 128×128
                    · TIFF 帧索引 {frame}（0-based）
                  </p>
                  <div className="row">
                    <button
                      disabled={position <= 0}
                      onClick={() =>
                        selectSample(page.rows[position - 1].sample)
                      }
                    >
                      上一个裁块
                    </button>
                    <button
                      disabled={
                        !page ||
                        position < 0 ||
                        position + 1 >= page.rows.length
                      }
                      onClick={() =>
                        selectSample(page.rows[position + 1].sample)
                      }
                    >
                      下一个裁块
                    </button>
                    <button
                      disabled={frame === 0}
                      onClick={() => setFrame(frame - 1)}
                    >
                      上一帧
                    </button>
                    <label>
                      帧{" "}
                      <select
                        aria-label="训练帧"
                        value={frame}
                        onChange={(e) => setFrame(Number(e.target.value))}
                      >
                        {Array.from({ length: view.frames }, (_, f) => (
                          <option key={f} value={f}>
                            {f + 1} / {view.frames} · index {f}
                          </option>
                        ))}
                      </select>
                    </label>
                    <button
                      disabled={frame + 1 === view.frames}
                      onClick={() => setFrame(frame + 1)}
                    >
                      下一帧
                    </button>
                  </div>
                  <div className="row">
                    <label>
                      标记范围{" "}
                      <select
                        aria-label="标记范围"
                        value={scope}
                        onChange={(e) => setScope(e.target.value)}
                      >
                        {Object.entries(scopes).map(([s, label]) => (
                          <option key={s} value={s}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      原因{" "}
                      <select
                        aria-label="标记原因"
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                      >
                        {Object.entries(reasons).map(([r, label]) => (
                          <option key={r} value={r}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <textarea
                    aria-label="标记备注"
                    placeholder="可选备注：异常的位置、形态或需要进一步检查的内容"
                    maxLength={2000}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                  />
                  <div className="row">
                    <button className="primary" onClick={() => save(true)}>
                      {busy
                        ? "保存中…"
                        : current?.active
                          ? "更新标记"
                          : scope === "crop_all"
                            ? "标记此裁块（全部帧）"
                            : "标记此帧"}
                    </button>
                    {current?.active && (
                      <button onClick={() => save(false)}>撤销当前标记</button>
                    )}
                    <span>
                      {scope === "frame"
                        ? "范围为整张原始 TIFF 帧，不只当前128×128裁块。"
                        : scope === "crop_all"
                          ? "范围为此128×128位置的全部真实帧。"
                          : "仅标记此128×128位置的当前原始帧。"}
                    </span>
                  </div>
                  {active.length > 0 && (
                    <details className="training-marks" open>
                      <summary>此位置相关标记 · {active.length}</summary>
                      {active.map((a: any) => (
                        <div className="row" key={a.id}>
                          <span>
                            ⚑ {scopes[a.scope]}
                            {a.frame_index !== null
                              ? ` · index ${a.frame_index}`
                              : ""}{" "}
                            · {reasons[a.reason]} · {a.note}
                          </span>
                          <button onClick={() => save(false, a)}>
                            撤销这条标记
                          </button>
                        </div>
                      ))}
                    </details>
                  )}
                </fieldset>
                <DisplayLink.Provider
                  value={{
                    reference: "frame",
                    report: onReport,
                    limits: report?.limits,
                  }}
                >
                  <section className="control-card">
                    <div className="row">
                      <label>
                        <input
                          type="checkbox"
                          checked={navigationLinked}
                          onChange={(e) =>
                            setNavigationLinked(e.target.checked)
                          }
                        />
                        联动裁块平移 / 缩放
                      </label>
                      <label>
                        <input
                          type="checkbox"
                          checked={linked}
                          onChange={(e) => setLinked(e.target.checked)}
                        />
                        联动裁块亮度（以此帧为准）
                      </label>
                      <label>
                        <input
                          type="checkbox"
                          checked={full}
                          onChange={(e) => setFull(e.target.checked)}
                        />
                        查看此帧全幅
                      </label>
                    </div>
                    {linked && (
                      <DisplayControls
                        value={display}
                        onChange={setDisplay}
                        effectiveLimits={report?.limits}
                        fullRangeLimits={report?.bounds}
                        adjustmentBounds={report?.adjustmentBounds}
                      />
                    )}
                  </section>
                  <div className="image-grid training-images">
                    {panel("frame", `原始帧 · index ${frame}`, true)}
                    {panel(
                      "coadd",
                      `全部 ${view.frames} 帧均值参考 · 有效像素平均`,
                      true,
                    )}
                  </div>
                  <details className="chart-card" open>
                    <summary>
                      此帧周边上下文 · x={view.context_bbox_xywh[0]}, y=
                      {view.context_bbox_xywh[1]}
                    </summary>
                    <p className="muted">
                      当前裁块在上下文中的起点为 x=
                      {view.bbox_xywh[0] - view.context_bbox_xywh[0]}, y=
                      {view.bbox_xywh[1] - view.context_bbox_xywh[1]}
                      ，大小128×128（黄色框，原生0-based坐标）。
                    </p>
                    {panel("context", "原始帧 · 周边上下文")}
                  </details>
                  {full && panel("full", `原始帧全幅 · index ${frame}`)}
                </DisplayLink.Provider>
                <details className="chart-card">
                  <summary>数据来源 / 坐标 / sigma</summary>
                  <p>
                    sigma
                    为数据目录单帧标定值，不是本页均值参考的噪声估计。本页未重放某一步的随机组帧和注入。
                  </p>
                  <pre>
                    {JSON.stringify(
                      {
                        dataset,
                        revision: view.revision,
                        sample,
                        asset_sha256: view.asset_sha256,
                        source_path: view.source_path,
                        frame_index: frame,
                        bbox_xywh: view.bbox_xywh,
                        source_shape: view.source_shape,
                        sigma_ref: view.sigma_ref,
                        sigma_frame: view.sigma_frame,
                      },
                      null,
                      2,
                    )}
                  </pre>
                </details>
              </>
            )}
          </section>
        </div>
      </div>
    </NavigationProvider>
  );
}
