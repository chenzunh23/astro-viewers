import React, {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { api, tile, viewerUrl } from "./transport";
import { ImageOverlay } from "./ImageOverlay";
import { SourcePhotometry } from "./SourcePhotometry";
import { sourceInspection } from "./source-inspection.js";
import { NavigationLink } from "./NavigationLink";
import {
  zscaleLimits,
  segmentationColor,
} from "./legacy/science.js";
import { DisplayControls, initialDisplay } from "./DisplayControls";
import { normalizeLimits } from "./display-window.js";
import { displayRgb } from "./display-rgb.js";
import {
  layerStyle,
  panView,
  requestBox,
  viewPoint,
  zoomView,
} from "./viewport.js";
export { DisplayControls, initialDisplay } from "./DisplayControls";
export type { Display } from "./DisplayControls";
export const DisplayLink = createContext<any>(null);
type ColorMap = readonly (readonly [number, number, number])[];

function drawImage(
  canvas: HTMLCanvasElement | null,
  pixels: any,
  limits: number[],
  stretch: string,
  seg?: any,
  rgba?: { width: number; height: number; values: Uint8ClampedArray },
  colorMap?: ColorMap,
  invert = false,
) {
  if (!canvas || !pixels) return;
  const [h, w] = pixels.shape,
    [low, high] = limits;
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d")!,
    image = ctx.createImageData(w, h);
  for (let i = 0; i < pixels.values.length; i++) {
    const value = pixels.values[i];
    let v = Math.max(0, Math.min(1, (value - low) / (high - low)));
    if (stretch === "asinh") v = Math.asinh(v * 10) / Math.asinh(10);
    if (stretch === "log") v = Math.log1p(v * 1000) / Math.log1p(1000);
    let rgb = displayRgb(value, v, colorMap, invert);
    if (rgba) {
      const x = pixels.box[0] + (i % w) * pixels.stride;
      const y = pixels.box[1] + Math.floor(i / w) * pixels.stride;
      if (x >= 0 && y >= 0 && x < rgba.width && y < rgba.height) {
        const index = (y * rgba.width + x) * 4;
        const alpha = rgba.values[index + 3] / 255;
        if (alpha > 0) rgb = rgb.map((value, channel) =>
          value * (1 - alpha) + rgba.values[index + channel] * alpha);
      }
    } else if (seg?.values[i] > 0) {
      const color = segmentationColor(seg.values[i]);
      rgb = rgb.map((x, j) => x * 0.45 + color[j] * 0.55);
    }
    // FITS y points up; both the raster and SVG use exactly this one y flip.
    const dest = ((h - 1 - Math.floor(i / w)) * w + (i % w)) * 4;
    image.data.set([...rgb, 255], dest);
  }
  ctx.putImageData(image, 0, 0);
}
export function ImagePanel({
  resource,
  title,
  shape,
  overlay,
  segmentation,
  segmentationAvailable,
  showSeg,
  showTruth,
  showFP,
  showTP,
  showExcluded,
  magRange,
  display,
  linked,
  requestInfo,
  displayName,
  highlightBox,
  maskOverlay,
  focusBox,
  onImagePoint,
  displayDefaults = initialDisplay,
  colors,
}: any) {
  const canvas = useRef<HTMLCanvasElement>(null),
    backdrop = useRef<HTMLCanvasElement>(null),
    viewport = useRef<HTMLDivElement>(null),
    histogram = useRef<HTMLCanvasElement>(null);
  const [info, setInfo] = useState<any>(null),
    [hdu, setHdu] = useState(0),
    [plane, setPlane] = useState(0),
    [localBox, setLocalBox] = useState<number[] | null>(null);
  const selected =
      info?.resource === resource
        ? info.hdus.find((x: any) => x.index === hdu)
        : null,
    imageShape = selected?.shape?.slice(-2),
    height = imageShape?.[0],
    width = imageShape?.[1];
  const navigation = useContext(NavigationLink);
  const navigationRef = useRef(navigation);
  navigationRef.current = navigation;
  const grid = `${width}x${height}`;
  const sharedBox = navigation?.boxes[grid];
  // A focus box is a native [x, y, width, height] science crop, used for
  // initial fit as well as independent zscale/contrast statistics.
  const resetBox = useMemo(() => focusBox ?? [0, 0, width, height],
    [width, height, focusBox?.join(",")]);
  const box = useMemo(
    () =>
      navigation?.enabled && width && height
        ? (sharedBox ?? [0, 0, width, height])
        : localBox,
    [navigation?.enabled, sharedBox, width, height, localBox],
  );
  const [pixels, setPixels] = useState<any>(null),
    [overview, setOverview] = useState<any>(null),
    [seg, setSeg] = useState<any>(null),
    [error, setError] = useState(""),
    [cursor, setCursor] = useState(""),
    [local, setLocal] = useState<typeof initialDisplay>(displayDefaults),
    [loading, setLoading] = useState(false),
    [dragging, setDragging] = useState(false);
  const [inspected, setInspected] = useState<any>(null);
  const [hovered, setHovered] = useState<any>(null);
  const drag = useRef<any>(null),
    boxRef = useRef(box);
  const imageKey = `${resource}:${hdu}:${plane}`;
  const imageKeyRef = useRef(imageKey);
  imageKeyRef.current = imageKey;
  boxRef.current = box;
  function updateBox(next: number[] | null) {
    boxRef.current = next;
    setLocalBox(next);
    // Only user actions publish. Initialization and received views never echo.
    // Record independent gestures too so re-linking adopts the last used view.
    if (next && width && height) navigationRef.current?.publish(grid, next);
  }
  const link = useContext(DisplayLink);
  const settings = linked ? display : local;
  // Use a fixed full-image overview. Navigation must never change the mapping.
  const autoLimits = useMemo(
    () => (overview ? zscaleLimits(overview.values, settings.contrast) : null),
    [overview, settings.contrast],
  );
  const adjustmentBounds = useMemo(
    () => (overview ? zscaleLimits(overview.values, 0.25) : null),
    [overview],
  );
  const bounds = useMemo(() => {
    if (!overview) return null;
    let low = Infinity,
      high = -Infinity;
    for (const value of overview.values)
      if (Number.isFinite(value)) {
        low = Math.min(low, value);
        high = Math.max(high, value);
      }
    return normalizeLimits([low, high]);
  }, [overview]);
  useEffect(() => {
    if (linked && link?.reference === displayName && autoLimits)
      link.report(autoLimits, bounds, adjustmentBounds);
  }, [
    linked,
    displayName,
    autoLimits,
    bounds,
    adjustmentBounds,
    link?.reference,
    link?.report,
  ]);
  const effective = linked ? link?.limits : settings.range === "full" ? bounds : autoLimits;
  const colorMap = useMemo(() => {
    if (!colors) return undefined;
    const stops: ColorMap = colors;
    return Array.from({ length: 256 }, (_, index) => {
      const position = (index / 255) * (stops.length - 1);
      const start = Math.floor(position);
      const a = stops[start];
      const b = stops[Math.min(start + 1, stops.length - 1)];
      return a.map((channel, i) => channel + (b[i] - channel) * (position - start)) as
        [number, number, number];
    });
  }, [colors]);
  const limits = useMemo(() => {
    let [low, high] = effective ?? [0, 1];
    if (settings.low.trim() !== "" && Number.isFinite(+settings.low))
      low = +settings.low;
    if (settings.high.trim() !== "" && Number.isFinite(+settings.high))
      high = +settings.high;
    return normalizeLimits([low, high]);
  }, [effective, settings.low, settings.high]);
  // Unlinking starts from the visible shared mapping instead of jumping to defaults.
  useEffect(() => {
    if (linked && link?.limits)
      setLocal({
        ...display,
        low: display.low || String(link.limits[0]),
        high: display.high || String(link.limits[1]),
      });
  }, [linked, display, link?.limits]);
  useEffect(() => {
    let live = true;
    setInfo(null);
    setLocalBox(null);
    setPixels(null);
    setOverview(null);
    setSeg(null);
    setError("");
    setInspected(null);
    setHovered(null);
    setCursor("");
    setPlane(0);
    if (shape) {
      setInfo({ resource, hdus: [{ index: 0, shape, header: [] }] });
      setHdu(0);
    } else
      api("/api/image-info?id=" + resource)
        .then((v) => {
          if (live) {
            setInfo({ ...v, resource });
            setHdu(v.hdus.find((x: any) => x.shape.length >= 2)?.index ?? 0);
          }
        })
        .catch((e) => {
          if (live) setError(String(e));
        });
    return () => {
      live = false;
    };
  }, [resource]);
  useEffect(() => {
    const pointerId = drag.current?.id;
    drag.current = null;
    setDragging(false);
    if (
      pointerId !== undefined &&
      viewport.current?.hasPointerCapture(pointerId)
    )
      viewport.current.releasePointerCapture(pointerId);
    setPixels(null);
    setOverview(null);
    setSeg(null);
    setCursor("");
    setInspected(null);
    if (!width || !height) return;
    setLocalBox(resetBox);
    let live = true;
    tile({
      resource,
      hdu,
      plane,
      box: resetBox,
      level: Math.max(0, Math.ceil(Math.log2(Math.max(resetBox[2], resetBox[3]) / 640))),
    })
      .then((v) => {
        if (live) setOverview(v);
      })
      .catch((e) => {
        if (live) setError(String(e));
      });
    return () => {
      live = false;
    };
  }, [resource, width, height, hdu, plane, resetBox]);
  useEffect(() => {
    // Unlink without jumping; new/remounted panels inherit the shared view.
    if (navigation?.enabled && width && height)
      setLocalBox(sharedBox ?? [0, 0, width, height]);
  }, [navigation?.enabled, sharedBox, resource, width, height, hdu, plane]);
  useEffect(() => {
    if (!box || !width || !height) return;
    let live = true;
    setLoading(true);
    // Reuse the displayed tile immediately; ask for detail after a short pause.
    const timer = window.setTimeout(() => {
      const region = requestBox(box, width, height);
      const request = {
        resource,
        hdu,
        plane,
        box: region,
        level: Math.max(
          0,
          Math.ceil(Math.log2(Math.max(region[2], region[3]) / 640)),
        ),
      };
      Promise.all([
        tile(request),
        segmentation && showSeg
          ? tile({ ...request, resource: segmentation })
          : segmentationAvailable && showSeg
            ? api("/api/segmentation?image=" + resource).then((s) =>
                tile({ ...request, resource: s.resource }),
              )
            : Promise.resolve(null),
      ])
        .then(([image, mask]) => {
          if (live) {
            setPixels(image);
            setSeg(mask);
            setError("");
          }
        })
        .catch((e) => {
          if (live) setError(String(e));
        })
        .finally(() => {
          if (live) setLoading(false);
        });
    }, 90);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [
    resource,
    box?.join(","),
    width,
    height,
    hdu,
    plane,
    segmentation,
    segmentationAvailable,
    showSeg,
  ]);
  useEffect(() => {
    if (!effective) return;
    drawImage(
      canvas.current,
      pixels,
      limits,
      settings.stretch,
      showSeg ? seg : null,
      showSeg ? maskOverlay : undefined,
      colorMap,
      settings.invert,
    );
    drawImage(backdrop.current, overview, limits, settings.stretch, undefined, undefined, colorMap, settings.invert);
    if (overview && histogram.current) {
      const [low, high] = limits,
        values = overview.values;
      const hc = histogram.current,
        ct = hc.getContext("2d")!;
      hc.width = 300;
      hc.height = 45;
      ct.clearRect(0, 0, 300, 45);
      const bins = new Array(80).fill(0);
      for (
        let i = 0;
        i < values.length;
        i += Math.max(1, Math.floor(values.length / 20000))
      ) {
        const n = Math.floor(((values[i] - low) / (high - low)) * 80);
        if (n >= 0 && n < 80) bins[n]++;
      }
      const max = Math.max(1, ...bins);
      ct.fillStyle = "#4cd6c1";
      bins.forEach((n, i) =>
        ct.fillRect(
          (i * 300) / 80,
          45 - (Math.log1p(n) / Math.log1p(max)) * 43,
          3,
          43,
        ),
      );
    }
  }, [pixels, overview, seg, showSeg, limits, settings.stretch, settings.invert, effective, maskOverlay, colorMap]);
  function zoom(factor: number, u = 0.5, v = 0.5) {
    const current = boxRef.current;
    if (current && width && height)
      updateBox(zoomView(current, factor, u, v, width, height));
  }
  useEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const wheel = (event: WheelEvent) => {
      if (!boxRef.current || !width || !height) return;
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      const delta =
        event.deltaY *
        (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? rect.height : 1);
      zoom(
        Math.exp(Math.max(-300, Math.min(300, delta)) * 0.002),
        (event.clientX - rect.left) / rect.width,
        1 - (event.clientY - rect.top) / rect.height,
      );
      if (drag.current) {
        drag.current.box = boxRef.current;
        drag.current.x = event.clientX;
        drag.current.y = event.clientY;
        drag.current.moved = true;
      }
    };
    element.addEventListener("wheel", wheel, { passive: false });
    return () => element.removeEventListener("wheel", wheel);
  }, [width, height]);
  function pointerPoint(event: { clientX: number; clientY: number }) {
    const rect = viewport.current?.getBoundingClientRect(),
      current = boxRef.current;
    if (!rect || !current) return null;
    const [x, y] = viewPoint(
      current,
      (event.clientX - rect.left) / rect.width,
      1 - (event.clientY - rect.top) / rect.height,
    );
    return x >= 0 && y >= 0 && x < width && y < height ? [x, y] : null;
  }
  function endDrag(event: React.PointerEvent<HTMLDivElement>, select = false) {
    const start = drag.current;
    if (!start || start.id !== event.pointerId) return;
    if (select && !start.moved) {
      const point = pointerPoint(event);
      setInspected(point && onImagePoint?.(point) ? null : inspectPoint(point));
    }
    drag.current = null;
    setDragging(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId))
      event.currentTarget.releasePointerCapture(event.pointerId);
  }
  function inspectPoint(point: number[] | null) {
    return sourceInspection(overlay, point, {
      showTruth,
      showTP,
      showFP,
      showExcluded,
      magRange,
      tolerance: boxRef.current
        ? Math.min(
            3,
            (5 * boxRef.current[2]) / (viewport.current?.clientWidth || 1),
          )
        : 2,
    });
  }
  useEffect(() => {
    setHovered(null);
  }, [
    overlay,
    showTruth,
    showTP,
    showFP,
    showExcluded,
    magRange,
    box,
    hdu,
    plane,
  ]);
  useEffect(() => {
    setInspected(null);
  }, [resource, overlay?.truth]);
  return (
    <article
      className="image-panel"
      data-display-min={limits[0]}
      data-display-max={limits[1]}
      data-stretch={settings.stretch}
      data-resource={resource}
      data-view-box={JSON.stringify(box)}
      data-render-box={JSON.stringify(pixels?.box)}
      data-request-loading={loading}
      data-native-shape={JSON.stringify([width, height])}
    >
      <div className="panel-title">
        <strong>{title}</strong>
        <a href={viewerUrl("/api/download?id=" + resource)}>Download</a>
      </div>
      {error && <p className="error">{error}</p>}
      {showSeg && !segmentation && !segmentationAvailable && !maskOverlay && (
        <p className="muted">此图没有可用的分割标签。</p>
      )}
      <div className="image-toolbar">
        <button onClick={() => zoom(0.5)}>＋</button>
        <button onClick={() => zoom(2)}>−</button>
        <button onClick={() => updateBox(resetBox)}>Fit</button>
        {info?.hdus.length > 1 && (
          <select
            aria-label="HDU"
            value={hdu}
            onChange={(e) => {
              setHdu(+e.target.value);
              setPlane(0);
            }}
          >
            {info.hdus
              .filter((x: any) => x.shape.length >= 2)
              .map((x: any) => (
                <option key={x.index} value={x.index}>
                  HDU {x.index} {x.name}
                </option>
              ))}
          </select>
        )}
        {selected?.shape.length === 3 && (
          <input
            aria-label="Plane"
            type="number"
            min="0"
            max={selected.shape[0] - 1}
            value={plane}
            onChange={(e) =>
              setPlane(
                Math.max(0, Math.min(selected.shape[0] - 1, +e.target.value)),
              )
            }
          />
        )}
        <span>
          {width} × {height} {selected?.unit || ""}{" "}
          {pixels?.level > 0
            ? `LOD ${pixels.level} · display only`
            : pixels
              ? "native pixels"
              : "loading…"}
        </span>
      </div>
      <div
        ref={viewport}
        className={`science-viewport${dragging ? " is-dragging" : ""}`}
        style={{ aspectRatio: width && height ? `${width} / ${height}` : "1" }}
        aria-label={`${title} · drag to pan, wheel to zoom`}
        onPointerDown={(event) => {
          if (event.button !== 0 || !boxRef.current || drag.current) return;
          event.preventDefault();
          setHovered(null);
          drag.current = {
            id: event.pointerId,
            x: event.clientX,
            y: event.clientY,
            box: boxRef.current,
            moved: false,
          };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          const start = drag.current;
          if (start?.id === event.pointerId) {
            const dx = event.clientX - start.x,
              dy = event.clientY - start.y;
            if (Math.hypot(dx, dy) > 4) start.moved = true;
            if (start.moved) {
              const rect = event.currentTarget.getBoundingClientRect();
              setDragging(true);
              updateBox(
                panView(
                  start.box,
                  dx,
                  dy,
                  rect.width,
                  rect.height,
                  width,
                  height,
                ),
              );
            }
          }
          const point = pointerPoint(event);
          const source = start ? null : inspectPoint(point);
          const rect = event.currentTarget.getBoundingClientRect();
          setHovered(
            source
              ? {
                  source,
                  left: Math.max(
                    4,
                    Math.min(event.clientX - rect.left + 12, rect.width - 300),
                  ),
                  top: Math.max(
                    4,
                    Math.min(event.clientY - rect.top + 12, rect.height - 190),
                  ),
                }
              : null,
          );
          if (!point) {
            setCursor("Outside image");
            return;
          }
          const [x, y] = point.map(Math.floor);
          const sample =
            pixels &&
            x >= pixels.box[0] &&
            y >= pixels.box[1] &&
            x < pixels.box[0] + pixels.box[2] &&
            y < pixels.box[1] + pixels.box[3]
              ? pixels
              : overview;
          if (!sample) return;
          const px = Math.floor((x - sample.box[0]) / sample.stride),
            py = Math.floor((y - sample.box[1]) / sample.stride);
          const value = sample.values[py * sample.shape[1] + px];
          setCursor(
            `x=${x} y=${y} · ${value?.toExponential(6)} (0-based array pixels${sample.level ? "; preview sample; double-click for native" : ""})`,
          );
        }}
        onPointerUp={(event) => endDrag(event, true)}
        onPointerLeave={() => setHovered(null)}
        onPointerCancel={(event) => endDrag(event)}
        onLostPointerCapture={(event) => endDrag(event)}
        onDoubleClick={async (event) => {
          const point = pointerPoint(event);
          if (!point) return;
          const [x, y] = point.map(Math.floor);
          const requestedImage = imageKey;
          try {
            const pixel = await api(
              `/api/pixel?id=${resource}&hdu=${hdu}&plane=${plane}&x=${x}&y=${y}`,
            );
            if (imageKeyRef.current === requestedImage)
              setCursor(JSON.stringify(pixel));
          } catch (err) {
            if (imageKeyRef.current === requestedImage) setError(String(err));
          }
        }}
      >
        {pixels && box && (
          <div className="science-layer" style={layerStyle(pixels, box)}>
            <canvas ref={canvas} className="science-image" aria-label={title} />
            <ImageOverlay
              pixels={pixels}
              overlay={overlay}
              showTruth={showTruth}
              showTP={showTP}
              showFP={showFP}
              showExcluded={showExcluded}
              magRange={magRange}
              highlightBox={highlightBox}
            />
          </div>
        )}
        {overview && box && (
          <div
            className="science-layer science-backdrop"
            style={layerStyle(overview, box)}
          >
            <canvas ref={backdrop} aria-hidden="true" />
          </div>
        )}
        {hovered && (
          <div
            className="source-tooltip"
            role="tooltip"
            style={{ left: hovered.left, top: hovered.top }}
          >
            <SourcePhotometry source={hovered.source} />
          </div>
        )}
      </div>
      <div className="pixel-readout">
        {cursor ||
          "鼠标拖动平移 · 滚轮围绕指针缩放 · Fit 复位 · 双击读取原始像素 / WCS"}
      </div>
      {inspected && (
        <details open>
          <summary>
            选中源 · {inspected.kind} ·{" "}
            {inspected.truth?.truth_index ?? inspected.blind?.detection_id}
          </summary>
          <SourcePhotometry source={inspected} />
          <pre>{JSON.stringify(inspected, null, 2)}</pre>
        </details>
      )}
      <div className="histogram">
        <canvas ref={histogram} />
        {colors && effective ? (
          <div className="image-colorbar" aria-label="Display color scale">
            <div style={{ background: `linear-gradient(to right, ${(colors as ColorMap)
              .map((rgb) => `rgb(${rgb.join(",")})`).join(",")})` }} />
            <span>{Number(limits[0].toPrecision(4))}</span>
            <span>{Number(limits[1].toPrecision(4))}</span>
          </div>
        ) : <span>{limits.map((x) => x.toExponential(3)).join(" → ")}</span>}
      </div>
      {!linked && (
        <DisplayControls
          value={local}
          onChange={setLocal}
          effectiveLimits={effective ? limits : undefined}
          adjustmentBounds={adjustmentBounds}
          fullRangeLimits={bounds}
          defaults={displayDefaults}
        />
      )}
      <details>
        <summary>FITS / metadata</summary>
        <p>NaN 显示为{colors ? "灰色" : "紫色"}。数值传输无损，预览降采样不参与测量。</p>
        <pre>
          {JSON.stringify(
            {
              resource,
              box: pixels?.box,
              dtype: pixels?.dtype,
              codec: pixels?.codec,
              raw_bytes: pixels?.byteLength,
              transferred_bytes: pixels?.payloadLength,
              sha256: info?.sha256,
              header: selected?.header,
              footprint_deg: selected?.footprint_deg,
            },
            null,
            2,
          )}
        </pre>
        {requestInfo && <pre>{JSON.stringify(requestInfo, null, 2)}</pre>}
      </details>
    </article>
  );
}
