import { useEffect, useMemo, useState } from "react";
import { ImagePanel } from "./ImagePanel";
import { initialDisplay, type Display } from "./DisplayControls";
import { NavigationLink } from "./NavigationLink";
import { SourcePhotometry } from "./SourcePhotometry";
import { candidateLayer, detailBox, masksAt, packedLayer, paintMasks, palette } from "./sam-instances.js";
import { jsonResource, viewerUrl } from "./transport";

const confidenceDisplay: Display = { ...initialDisplay, range: "full" };
const inferno = [
  [0, 0, 4], [33, 12, 74], [87, 16, 110], [138, 34, 106], [188, 55, 84],
  [228, 90, 49], [249, 142, 9], [249, 203, 53], [252, 255, 164],
] as const;

export function SamImagePanel({ panel: p, label, title, band, display, linked, showTP, showSeg, showConfidence }: any) {
  const id = p.mask_instances;
  const layerId = p.mask_layer_resource || id;
  const [loaded, setLoaded] = useState<{ id: string; layer?: any; error?: boolean } | null>(null);
  const [selection, setSelection] = useState<{ row: number; hits: number[] } | null>(null);
  const [showDetailMask, setShowDetailMask] = useState(true);
  const loadAttempt = layerId && loaded?.id === layerId ? loaded : null;
  const layer = loadAttempt?.layer;
  useEffect(() => {
    if ((!showSeg && !selection) || !layerId) return;
    const controller = new AbortController();
    const request = p.mask_layer_resource ? jsonResource(layerId) :
      fetch(viewerUrl(`/sam-instances/${id}.json`), { signal: controller.signal })
      .then((result) => {
        if (!result.ok) throw Error(String(result.status));
        return result.json();
      });
    request
      .then((data) => {
        if (!controller.signal.aborted) setLoaded({ id: layerId, layer: packedLayer(data) });
      })
      .catch(() => {
        if (!controller.signal.aborted) setLoaded({ id: layerId, error: true });
      });
    return () => controller.abort();
  }, [showSeg || Boolean(selection), layerId]);
  const mask = layer?.instances.find((m: any) => m.row === selection?.row);
  const paint = useMemo(() => showSeg && layer ? paintMasks(layer, {
    selected: selection?.row,
  }) : undefined, [layer, showSeg, selection?.row]);
  const detail = useMemo(() => mask ? paintMasks(layer, { only: mask.row, outline: false }) : undefined, [layer, mask]);
  const focusBox = useMemo(() => mask && detailBox(layer, mask), [layer, mask]);
  const blind = selection && p.catalogs?.[selection.row];
  const alternatives = selection && layer?.candidates?.iou[selection.row];
  const candidateFocus = alternatives && selection && (() => {
    const bounds = alternatives.flatMap((_: number, token: number) =>
      candidateLayer(layer, selection.row, token).instances);
    const x = Math.round(blind?.x ?? 256), y = Math.round(blind?.y ?? 256);
    return detailBox(layer, {
      x0: Math.min(x, ...bounds.map((m: any) => m.x0)), y0: Math.min(y, ...bounds.map((m: any) => m.y0)),
      x1: Math.max(x, ...bounds.map((m: any) => m.x1)), y1: Math.max(y, ...bounds.map((m: any) => m.y1)),
    });
  })();
  function pick(point: number[]) {
    if (!id) return false;
    const hits = showSeg && layer ? masksAt(layer, point).map((hit: any) => hit.row) : [];
    const centers = (p.catalogs || []).map((row: any, i: number) => ({
      i, distance: Math.hypot(row.x - point[0], row.y - point[1]),
    })).filter((row: any) => row.distance <= 4).sort((a: any, b: any) => a.distance - b.distance);
    const matches = [...new Set<number>([...centers.map((row: any) => row.i), ...hits])];
    if (!matches.length) return false;
    setSelection({ row: matches[0], hits: matches });
    setShowDetailMask(true);
    return true;
  }

  return (
    <div>
      <p>
        <strong>{label} · {band}</strong>{" · "}{p.status_label}
        {p.n_detections != null && ` · ${p.n_detections} 个检出`}
        {p.valid_fraction != null && p.valid_fraction < 1 && ` · 有效覆盖 ${(100 * p.valid_fraction).toFixed(1)}%`}
        {id && <> · <a href={viewerUrl(`/api/download?id=${id}`)}>实例 masks (NPZ)</a></>}
      </p>
      {p.reason && <p className="muted">{p.reason}</p>}
      {showSeg && layer && (
        <p className="muted">
          {layer.instances.length ? "点击彩色 mask 查看该实例；重叠处默认选较小的源，也可在详情里切换。" : "此组合没有非空实例 mask。"}
        </p>
      )}
      {showSeg && id && !loadAttempt && <p className="muted">正在加载实例 masks…</p>}
      {showSeg && loadAttempt?.error && <p className="error">实例图层未能加载；仅显示 mask 并集。</p>}
      {showSeg && !id && !p.mask_png && <p className="muted">此输入没有可显示的 mask。</p>}
      {id && Boolean(p.catalogs?.length) && <label>
        检出源{" "}
        <select aria-label="检出源" value={selection?.row ?? ""} onChange={event => {
          const value = event.target.value;
          setSelection(value === "" ? null : { row: Number(value), hits: [Number(value)] });
          setShowDetailMask(true);
        }}>
          <option value="">选择源</option>
          {p.catalogs.map((row: any, i: number) => <option key={i} value={i}>
            #{i+1} ({row.x?.toFixed(1)}, {row.y?.toFixed(1)})
          </option>)}
        </select>
      </label>}
      <div className={selection && mask && !alternatives ? "sam-view-pair sam-view-selected" : "sam-view-pair"}>
      {p.image_resource && (
        <ImagePanel
          displayName={p.model} title={title}
          resource={p.image_resource} segmentation={loadAttempt?.error ? p.segmentation_resource : undefined}
          maskOverlay={paint} onImagePoint={pick}
          shape={p.image.shape} showSeg={showSeg && !!(paint || (loadAttempt?.error && p.segmentation_resource))}
          showTP={showTP} overlay={{ catalogs: p.catalogs }} display={display} linked={linked}
        />
      )}
      {selection && p.image_resource && (
        <section className="control-card sam-mask-detail" aria-label="选中 mask">
          <div className="panel-title">
            <strong style={{ color: `rgb(${palette[mask?.color ?? selection.row % palette.length].join(",")})` }}>实例 #{selection.row + 1}</strong>
            <button onClick={() => setSelection(null)}>关闭小图</button>
          </div>
          {selection!.hits.length > 1 && (
            <label>
              此像素命中 {selection!.hits.length} 个实例{" "}
              <select aria-label="重叠 mask" value={mask.row}
                onChange={(e) => setSelection({ ...selection!, row: Number(e.target.value) })}>
                {selection!.hits.map((row) => (
                  <option key={row} value={row}>实例 #{row + 1}</option>
                ))}
              </select>
            </label>
          )}
          {blind && <SourcePhotometry source={{ kind: "SAM 检出", blind }} />}
          {!layer && <p role="status">{loadAttempt?.error ? "实例图层加载失败" : "正在加载候选 mask…"}</p>}
          <label><input type="checkbox" checked={showDetailMask}
            onChange={(e) => setShowDetailMask(e.target.checked)} /> 显示选中 mask</label>
          <NavigationLink.Provider value={null}>
            {alternatives ? <div className="sam-candidates">
              {alternatives.map((iou: number, token: number) => {
                const chosen = layer.candidates.selected[selection.row] === token;
                const area = layer.candidates.area[selection.row][token];
                const stability = layer.candidates.stability[selection.row][token];
                return <article key={token} className={chosen ? "sam-chosen" : ""}>
                  <strong>候选 {token + 1}{chosen && " · 已选"}</strong>
                  <p><span className="sam-iou">预测 IoU {iou.toFixed(3)}</span>{" · "}
                    <span className="sam-stability">Stability {stability.toFixed(3)}</span>{" · "}
                    {area ? area + " px" : "空 mask"}</p>
                  <ImagePanel title={`候选 ${token + 1} · ${band}`}
                    resource={p.image_resource} shape={p.image.shape} focusBox={candidateFocus}
                    display={display} maskOverlay={paintMasks(candidateLayer(layer, selection.row, token), { outline: false })}
                    showSeg={showDetailMask} linked={false} />
                </article>;
              })}
            </div> : mask && <ImagePanel key={mask.row} title={`实例 #${mask.row + 1} · ${band}`}
              resource={p.image_resource} shape={p.image.shape} focusBox={focusBox}
              maskOverlay={detail} showSeg={showDetailMask} linked={false} />}
            {layer && !alternatives && <p className="muted">历史归档只包含已选实例。</p>}
          </NavigationLink.Provider>
        </section>
      )}
      </div>
      {showSeg && p.mask_png && (
        <details open><summary>原归档的 mask 渲染图（无逐实例像素，不能点击分离）</summary>
          <img src={viewerUrl(p.mask_png)} alt="原 SAM mask 渲染图" style={{ maxWidth: "100%" }} />
        </details>
      )}
      {showConfidence && (p.confidence_resource ? (
        <ImagePanel
          displayName={p.model + "-confidence"} title="Ordinal expectation（0–4）"
          resource={p.confidence_resource} shape={p.image.shape}
          overlay={{ catalogs: p.catalogs }} showTP={showTP}
          displayDefaults={confidenceDisplay} colors={inferno} linked={false}
        />
      ) : <p className="muted">此输入没有可显示的 confidence 图。</p>)}
      {p.image_resource && <details>
        <summary>输入来源与坐标</summary>
        <pre>{JSON.stringify(p.checkpoint ? {
          checkpoint: p.checkpoint, input: p.input_source, scaling: p.scaling,
          inference: p.inference_parameters, frame: p.origin,
        } : p.origin, null, 2)}</pre>
      </details>}
    </div>
  );
}
