import React from "react";
import { color } from "./Plots";
import { ExpandableChart } from "./ExpandableChart";
import { ChartLegend } from "./ChartLegend";

// Read the same frozen bins used by the scientific curves. Never infer counts
// from rounded ratios or add GT once per model.
export function CountPlot({ series, range }: any) {
  const [log, setLog] = React.useState(false);
  const usable = series.filter((s: any) =>
    s.rows?.some((r: any) => [r.GT, r.TP, r.FP].every(Number.isFinite)),
  );
  return (
    <ExpandableChart
      title="GT / TP / FP counts vs mag"
      metric="counts"
      legend={
        usable.length > 0 && (
          <div className="count-legend">
            <ChartLegend
              series={[
                {
                  id: "count-ground-truth",
                  model: "count-ground-truth",
                  label: "GT（相同计数只展示一次）",
                  color: "#acb8c2",
                },
                ...usable.map((s: any, i: number) => ({
                  ...s,
                  color: s.color || color(i),
                })),
              ]}
            />
            <p className="muted">实心：TP · 斜线：FP</p>
          </div>
        )
      }
    >
      {(enlarged) => (
        <CountContent
          series={usable}
          range={range}
          log={log}
          setLog={setLog}
          compact={!enlarged}
        />
      )}
    </ExpandableChart>
  );
}

function CountContent({ series: usable, range, log, setLog, compact }: any) {
  const id = React.useId().replace(/:/g, "");
  const [lo, hi] = range;
  const W = compact ? 440 : 720,
    H = compact ? 320 : 350,
    left = 65,
    right = W - (compact ? 15 : 30),
    top = 25,
    bottom = H - 60;
  const tickCount = compact ? 5 : 7;
  const x = (v: number) => left + ((v - lo) / (hi - lo)) * (right - left);
  const visible = (rows: any[]) =>
    rows.filter((r) => r.mag_min < hi && r.mag_max > lo);
  const truths = new Map<string, any>();
  for (const s of usable) {
    const key = JSON.stringify(
      s.rows.map((r: any) => [r.mag_min, r.mag_max, r.GT]),
    );
    if (!truths.has(key)) truths.set(key, { ...s, labels: [s.label] });
    else truths.get(key).labels.push(s.label);
  }
  const gt = [...truths.values()];
  const maximum = Math.max(
    1,
    ...usable.flatMap((s: any) =>
      visible(s.rows).map((r: any) => Math.max(r.GT, r.TP + r.FP)),
    ),
  );
  const ymax = maximum * 1.08;
  const transform = (v: number) => (log ? Math.log10(1 + v) : v);
  const y = (v: number) =>
    bottom - (transform(v) / transform(ymax)) * (bottom - top);
  const yticks = log
    ? [
        0,
        ...Array.from(
          { length: Math.floor(Math.log10(ymax)) + 1 },
          (_, i) => 10 ** i,
        ),
      ]
    : Array.from({ length: 6 }, (_, i) => Math.round((ymax * i) / 5));
  const total = gt.length + usable.length;
  return (
    <>
      <div className="row auxiliary-controls">
        <label>
          <input
            type="checkbox"
            aria-label="Log counts"
            checked={log}
            onChange={(e) => setLog(e.target.checked)}
          />
          对数计数 log₁₀(1+N)
        </label>
      </div>
      {!usable.length ? (
        <p className="muted">当前选择没有可用的分箱计数。</p>
      ) : (
        <>
          <svg
            viewBox={`0 0 ${W} ${H}`}
            role="img"
            aria-label="GT TP FP counts"
            className="plot counts-plot"
          >
            <defs>
              <clipPath id={`${id}clip`}>
                <rect
                  x={left}
                  y={top}
                  width={right - left}
                  height={bottom - top}
                />
              </clipPath>
              <pattern
                id={`${id}fp`}
                width="6"
                height="6"
                patternUnits="userSpaceOnUse"
              >
                <path
                  d="M-1,1 L1,-1 M0,6 L6,0 M5,7 L7,5"
                  stroke="#07131d"
                  strokeWidth="1.5"
                />
              </pattern>
            </defs>
            {Array.from(
              { length: tickCount },
              (_, i) => lo + ((hi - lo) * i) / (tickCount - 1),
            ).map((v) => (
              <g key={v}>
                <line
                  x1={x(v)}
                  x2={x(v)}
                  y1={top}
                  y2={bottom}
                  className="gridline"
                />
                <text x={x(v)} y={bottom + 23} textAnchor="middle">
                  {v.toFixed(1)}
                </text>
              </g>
            ))}
            {[...new Set(yticks)].map((v) => (
              <g key={v}>
                <line
                  x1={left}
                  x2={right}
                  y1={y(v)}
                  y2={y(v)}
                  className="gridline"
                />
                <text x={left - 8} y={y(v) + 4} textAnchor="end">
                  {v.toLocaleString()}
                </text>
              </g>
            ))}
            <g clipPath={`url(#${id}clip)`}>
              {[...gt, ...usable].map((s: any, i: number) =>
                visible(s.rows).map((r: any) => {
                  const truth = i < gt.length;
                  const width = ((x(r.mag_max) - x(r.mag_min)) * 0.88) / total;
                  const center =
                    x(r.mag_center) + (i - (total - 1) / 2) * width;
                  const fill = truth
                    ? "#acb8c2"
                    : s.color || color(i - gt.length);
                  const values = truth
                    ? [["GT", 0, r.GT]]
                    : [
                        ["TP", 0, r.TP],
                        ["FP", r.TP, r.FP],
                      ];
                  return (
                    <g
                      key={`${s.id}-${r.mag_min}`}
                      data-count-arm={truth ? `GT:${s.id}` : s.id}
                    >
                      {values.map(([kind, base, count]: any) => (
                        <g key={kind}>
                          <rect
                            data-count-kind={kind}
                            data-mag-min={r.mag_min}
                            data-mag-max={r.mag_max}
                            data-count={count}
                            x={center - width * 0.44}
                            width={width * 0.88}
                            y={y(base + count)}
                            height={Math.max(0, y(base) - y(base + count))}
                            fill={fill}
                          >
                            <title>
                              {truth ? `GT: ${s.labels.join(" / ")}` : s.label}
                              {"\n"}
                              bin {r.mag_min}–{r.mag_max}: {kind}={count}
                              {"\n"}
                              {kind === "FP"
                                ? "按检出孔径星等分箱；沿用原 mask 规则"
                                : "按注入真值孔径星等分箱"}
                            </title>
                          </rect>
                          {kind === "FP" && (
                            <rect
                              x={center - width * 0.44}
                              width={width * 0.88}
                              y={y(base + count)}
                              height={Math.max(0, y(base) - y(base + count))}
                              fill={`url(#${id}fp)`}
                              pointerEvents="none"
                            />
                          )}
                        </g>
                      ))}
                    </g>
                  );
                }),
              )}
            </g>
            <text x={W / 2} y={H - 10} textAnchor="middle">
              {compact
                ? "Aperture magnitude [AB]"
                : "Aperture magnitude [AB] · GT/TP: truth · FP: detected"}
            </text>
            <text
              transform={`translate(16 ${(top + bottom) / 2}) rotate(-90)`}
              textAnchor="middle"
            >
              Counts / bin
            </text>
          </svg>
          <p className="muted">
            GT、TP 按注入真值孔径星等分箱，FP
            按检出孔径星等分箱，并沿用原评测的源 mask 规则。 堆叠高度对应现有
            purity 的 TP+FP
            分母，不是统一检出星等轴上的总检出数。悬停查看原始计数。
          </p>
        </>
      )}
    </>
  );
}
