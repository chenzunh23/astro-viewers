import React from "react";
const colors = [
  "#4cd6c1",
  "#f9ba69",
  "#a69afa",
  "#fa809d",
  "#70b5ff",
  "#cedb77",
  "#eb92ee",
  "#89d6ff",
  "#e0aa8c",
  "#aaa",
];
export const color = (index: number) => colors[index % colors.length];
export function ScientificPlot({
  series,
  metric,
  depths,
  plusOne,
  showDepth,
  showHalf = true,
  range,
  boxRange,
  sideBySide,
  compact = false,
}: any) {
  const W = compact ? 440 : 720,
    H = compact ? 320 : 350,
    left = compact ? 50 : 60,
    right = W - (compact ? 15 : 30),
    top = 25,
    bottom = H - 60;
  const [lo, hi] = range,
    isBox = metric === "photometry";
  const [ylo, yhi] = isBox ? boxRange : [0, 1.04];
  const x = (v: number) => left + ((v - lo) / (hi - lo)) * (right - left),
    y = (v: number) => bottom - ((v - ylo) / (yhi - ylo)) * (bottom - top);
  const clipId = React.useId().replace(/:/g, "");
  const tickCount = compact ? 5 : 7;
  const ticks = Array.from(
    { length: tickCount },
    (_, i) => lo + ((hi - lo) * i) / (tickCount - 1),
  );
  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={isBox ? "Forced photometry" : metric}
      className="plot"
    >
      <defs>
        <clipPath id={clipId}>
          <rect x={left} y={top} width={right - left} height={bottom - top} />
        </clipPath>
      </defs>
      {ticks.map((v) => (
        <g key={v}>
          <line x1={x(v)} x2={x(v)} y1={top} y2={bottom} className="gridline" />
          <text x={x(v)} y={bottom + 23} textAnchor="middle">
            {v.toFixed(1)}
          </text>
        </g>
      ))}
      {Array.from({ length: 6 }, (_, i) => ylo + ((yhi - ylo) * i) / 5).map(
        (v) => (
          <g key={v}>
            <line
              x1={left}
              x2={right}
              y1={y(v)}
              y2={y(v)}
              className="gridline"
            />
            <text x={left - 9} y={y(v) + 4} textAnchor="end">
              {v.toFixed(2)}
            </text>
          </g>
        ),
      )}
      <g clipPath={`url(#${clipId})`}>
        {!isBox && (
          <line
            x1={left}
            x2={right}
            y1={y(0.9)}
            y2={y(0.9)}
            stroke="#8c9ba7"
            strokeDasharray="5 5"
          />
        )}
        {!isBox && showHalf && (
          <g data-threshold="50">
            <line
              x1={left}
              x2={right}
              y1={y(0.5)}
              y2={y(0.5)}
              stroke="#8c9ba7"
              strokeDasharray="2 5"
            />
            <text x={left + 5} y={y(0.5) - 5}>
              50%
            </text>
          </g>
        )}
        {isBox && (
          <line
            x1={left}
            x2={right}
            y1={y(0)}
            y2={y(0)}
            stroke="#d8e4ec"
            strokeDasharray="5 5"
          />
        )}
        {series.map((s: any, index: number) => {
          const rows = s.rows || [],
            stroke = s.color || color(index);
          if (isBox)
            return (
              <g key={s.id}>
                {rows
                  .filter(
                    (r: any) =>
                      r.five_number && r.mag_center >= lo && r.mag_center <= hi,
                  )
                  .map((r: any, j: number) => {
                    const [wl, q1, med, q3, wh] = r.five_number,
                      binWidth = (x(r.mag_max) - x(r.mag_min)) * 0.8;
                    const width = sideBySide
                      ? Math.max(1, binWidth / Math.max(1, series.length))
                      : Math.min(12, binWidth * 0.7);
                    const center =
                      x(r.mag_center) +
                      (sideBySide
                        ? (index - (series.length - 1) / 2) * width
                        : 0);
                    return (
                      <g key={j} stroke={stroke} fill={stroke} fillOpacity=".1">
                        <title>
                          {s.label} · [{r.mag_min},{r.mag_max}) · N={r.n}/
                          {r.n_total} · detected={r.n_detected} ·
                          non-detections={r.n_undetected}
                          {"\n"}whisker/Q1/median/Q3/whisker:{" "}
                          {r.five_number.join(", ")}
                          {"\n"}outliers: {r.outliers_low} / {r.outliers_high}
                        </title>
                        <line x1={center} x2={center} y1={y(wl)} y2={y(wh)} />
                        <line
                          x1={center - width * 0.3}
                          x2={center + width * 0.3}
                          y1={y(wl)}
                          y2={y(wl)}
                        />
                        <line
                          x1={center - width * 0.3}
                          x2={center + width * 0.3}
                          y1={y(wh)}
                          y2={y(wh)}
                        />
                        <rect
                          x={center - width * 0.4}
                          width={width * 0.8}
                          y={y(q3)}
                          height={Math.max(0, y(q1) - y(q3))}
                        />
                        <line
                          x1={center - width * 0.4}
                          x2={center + width * 0.4}
                          y1={y(med)}
                          y2={y(med)}
                          strokeWidth="2"
                        />
                      </g>
                    );
                  })}
              </g>
            );
          let path = "",
            pen = false;
          for (const r of rows) {
            const value = r[metric];
            if (
              value == null ||
              r.valid?.[metric] === false ||
              !Number.isFinite(value)
            ) {
              pen = false;
              continue;
            }
            path += `${pen ? "L" : "M"}${x(r.mag_center)},${y(value)} `;
            pen = true;
          }
          return (
            <g key={s.id}>
              <path d={path} stroke={stroke} fill="none" strokeWidth="2" />
              {rows
                .filter(
                  (r: any) =>
                    Number.isFinite(r[metric]) && r.valid?.[metric] !== false,
                )
                .map((r: any, j: number) => (
                  <circle
                    key={j}
                    cx={x(r.mag_center)}
                    cy={y(r[metric])}
                    r="2"
                    fill={stroke}
                  >
                    <title>
                      {s.label} · mag={r.mag_center} · {metric}={r[metric]} ·
                      GT={r.GT} TP={r.TP} FP={r.FP} FN={r.FN}
                    </title>
                  </circle>
                ))}
              {Number.isFinite(s.depth) && (
                <g>
                  <circle cx={x(s.depth)} cy={y(0.9)} r="4" fill={stroke} />
                  <text
                    x={x(s.depth) + 4}
                    y={Math.min(bottom - 12, y(0.9) + 18 + index * 14)}
                    fill={stroke}
                  >
                    {s.depth.toFixed(3)}
                  </text>
                </g>
              )}
              {showHalf && Number.isFinite(s.depth50) && (
                <g
                  data-depth-marker="50"
                  data-arm={s.model}
                  data-value={s.depth50}
                >
                  <title>
                    {s.label} · 50% · {s.depth50.toFixed(3)} mag · 首次下降交点
                  </title>
                  <circle
                    cx={x(s.depth50)}
                    cy={y(0.5)}
                    r="4"
                    fill="#0d1c27"
                    stroke={stroke}
                    strokeWidth="2"
                  />
                  <text
                    x={x(s.depth50) + 4}
                    y={Math.min(bottom - 12, y(0.5) + 18 + index * 14)}
                    fill={stroke}
                  >
                    {s.depth50.toFixed(3)}
                  </text>
                </g>
              )}
            </g>
          );
        })}
        {depths.flatMap((d: any, i: number) =>
          [
            ...(showDepth ? [{ value: d.depth3, label: "3σ" }] : []),
            ...(plusOne ? [{ value: d.depth3 + 1, label: "3σ+1" }] : []),
          ].map((v) => (
            <g key={d.key + v.label} data-reference={d.key}>
              <line
                x1={x(v.value)}
                x2={x(v.value)}
                y1={top}
                y2={bottom}
                stroke="#d9bf75"
                strokeDasharray={v.label === "3σ" ? "7 5" : "2 5"}
              />
              <text x={x(v.value) + 4} y={top + 12 + i * 13} fill="#d9bf75">
                {v.label} {v.value.toFixed(2)}
              </text>
              <title>
                {d.key} · aperture radius {d.aperture_radius_pixels}px · sigma=
                {d.sigma_aperture} · {d.definition}
              </title>
            </g>
          )),
        )}
      </g>
      <text x={W / 2} y={H - 10} textAnchor="middle">
        Injected aperture magnitude [AB]
      </text>
      <text
        transform={`translate(15 ${(top + bottom) / 2}) rotate(-90)`}
        textAnchor="middle"
      >
        {isBox ? "(forced flux − truth flux) / truth flux" : metric}
      </text>
    </svg>
  );
}
