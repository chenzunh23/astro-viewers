import React, { useEffect, useId, useRef, useState } from "react";
import { api } from "./transport";
import { ExpandableChart } from "./ExpandableChart";
import { color } from "./Plots";
import {
  pairedLayout,
  visiblePairedSeries,
  clippedOutlierPath,
  pairedOperatorLabels,
  pairedOperatorOptions,
  selectedPairedOperator,
} from "./paired-photometry";

const number = (v: number) =>
  Math.abs(v) >= 10000 || (Math.abs(v) > 0 && Math.abs(v) < 0.001)
    ? v.toExponential(3)
    : v.toFixed(4);

function PairedPlot({
  cohort,
  series,
  range,
  rawRange,
  showDepth,
  outliers,
}: any) {
  const clip = useId().replace(/:/g, "");
  const [hover, setHover] = useState<any>(null);
  const layout = pairedLayout(cohort.bins, range);
  if (!layout) return <p className="muted">当前星等范围没有配对仿真数据。</p>;
  const { visible, blank, x, blankX, blankStart } = layout;
  const W = 1100,
    H = 770,
    left = 72,
    right = 1080;
  const width = Math.min(
    18,
    ((x(visible[0].mag + 0.25) - x(visible[0].mag)) * 0.78) /
      Math.max(1, series.length),
  );
  const panels = [
    {
      metric: "raw",
      top: 60,
      bottom: 325,
      limits: rawRange,
      title:
        cohort.measurement === "paired"
          ? "注入前后差分 − GT · 最右为同位置注入前背景（GT=0）"
          : cohort.population_kind === "variable_magnitude_bins"
            ? "Flux − GT · 最右为同位置注入前背景（注入 GT=0）"
            : "Flux − GT · 最右为注入前空背景 (GT=0)",
      label: `${cohort.measurement === "paired" ? "F_after − F_before" : "F"} − F_GT (ZP ${cohort.zeropoint.toFixed(4)} flux)`,
    },
    {
      metric: "relative",
      top: 455,
      bottom: 715,
      limits: [-2, 2],
      title:
        cohort.measurement === "paired"
          ? "(注入前后差分 − GT) / GT · 空背景不归一化"
          : "(Flux − GT) / GT · 空背景不归一化",
      label:
        cohort.measurement === "paired"
          ? "(F_after − F_before − F_GT) / F_GT"
          : "(F − F_GT) / F_GT",
    },
  ];
  function focus(item: any, stats: any, bin: any, metric: string) {
    setHover({ item, stats, bin, metric });
  }
  return (
    <>
      <svg
        className="plot paired-plot"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label="配对空背景与注入源孔径测光箱线图"
        data-cohort={cohort.id}
      >
        {panels.map(
          ({ metric, top, bottom, limits: [lo, hi], title, label }) => {
            const y = (v: number) =>
              bottom - ((v - lo) / (hi - lo)) * (bottom - top);
            const clipId = `${clip}-${metric}`;
            return (
              <g
                key={metric}
                data-paired-panel={metric}
                data-y-min={lo}
                data-y-max={hi}
              >
                <defs>
                  <clipPath id={clipId}>
                    <rect
                      x={left}
                      y={top}
                      width={right - left}
                      height={bottom - top}
                    />
                  </clipPath>
                </defs>
                <text x={left} y={top - 22} className="paired-panel-title">
                  {title}
                </text>
                <rect
                  x={blankStart}
                  y={top}
                  width={right - blankStart}
                  height={bottom - top}
                  fill="#20313a"
                  opacity=".5"
                />
                <line
                  x1={blankStart}
                  x2={blankStart}
                  y1={top}
                  y2={bottom}
                  stroke="#7b91a0"
                  strokeDasharray="4 4"
                />
                {[0, 1, 2, 3, 4].map((i) => {
                  const v = lo + ((hi - lo) * i) / 4;
                  return (
                    <g key={i}>
                      <line
                        className="gridline"
                        x1={left}
                        x2={right}
                        y1={y(v)}
                        y2={y(v)}
                      />
                      <text x={left - 8} y={y(v) + 4} textAnchor="end">
                        {number(v)}
                      </text>
                    </g>
                  );
                })}
                <text
                  transform={`translate(17 ${(top + bottom) / 2}) rotate(-90)`}
                  textAnchor="middle"
                >
                  {label}
                </text>
                {visible.map((bin: any) => (
                  <g key={bin.slot}>
                    <line
                      className="gridline"
                      x1={x(bin.mag)}
                      x2={x(bin.mag)}
                      y1={top}
                      y2={bottom}
                      strokeDasharray="2 5"
                    />
                    <text
                      transform={`translate(${x(bin.mag)} ${bottom + 22}) rotate(-40)`}
                      textAnchor="end"
                    >
                      {bin.mag.toFixed(2)}
                    </text>
                    {metric === "raw" && (
                      <text x={x(bin.mag)} y={top - 4} textAnchor="middle">
                        {bin.snr.toFixed(2)}
                      </text>
                    )}
                  </g>
                ))}
                {metric === "raw" ? (
                  <>
                    <text x={blankX} y={top - 4} textAnchor="middle">
                      0
                    </text>
                    <text x={blankX} y={bottom + 23} textAnchor="middle">
                      ∞
                    </text>
                  </>
                ) : (
                  <text x={blankX} y={(top + bottom) / 2} textAnchor="middle">
                    GT=0 · 不绘制
                  </text>
                )}
                <g clipPath={`url(#${clipId})`}>
                  <line
                    x1={left}
                    x2={right}
                    y1={y(0)}
                    y2={y(0)}
                    stroke="#9bacb7"
                    strokeDasharray="5 3"
                  />
                  {showDepth && (
                    <g>
                      <line
                        data-paired-depth={cohort.magnitude3sigma}
                        x1={x(cohort.magnitude3sigma)}
                        x2={x(cohort.magnitude3sigma)}
                        y1={top}
                        y2={bottom}
                        stroke="#eb92ee"
                        strokeDasharray="2 4"
                      />
                      <text
                        x={x(cohort.magnitude3sigma) + 5}
                        y={top + 15}
                        fill="#eb92ee"
                      >
                        3σ
                      </text>
                    </g>
                  )}
                  {series.flatMap((item: any, si: number) => {
                    const parts = visible.map((bin: any) => ({
                      bin,
                      stats: item.rows[bin.slot][metric],
                      mag: bin.mag,
                    }));
                    if (metric === "raw")
                      parts.push({ bin: null, stats: item.blank, mag: blank });
                    return parts.map(({ bin, stats, mag }: any) => {
                      const cx =
                        x(mag) + (si - (series.length - 1) / 2) * width;
                      const qtop = y(stats.q75),
                        qbottom = y(stats.q25);
                      const tooltip = `${item.label} · ${bin ? bin.mag.toFixed(6) + " AB" : "空背景 ∞"}\nn=${stats.n}; P5=${number(stats.p05)}; Q25=${number(stats.q25)}; median=${number(stats.median)}; Q75=${number(stats.q75)}; P95=${number(stats.p95)}\nmean=${number(stats.mean)}; std=${number(stats.std)}; 离群点=${stats.outliers.length}`;
                      return (
                        <g
                          key={`${item.id}-${bin?.slot ?? "blank"}`}
                          data-paired-box={metric}
                          data-slot={bin?.slot ?? "blank"}
                          data-series={item.id}
                          data-checkpoint={item.checkpoint_ids?.[0] || "coadd"}
                          data-center={cx}
                          data-median={stats.median}
                          role="button"
                          tabIndex={0}
                          aria-label={tooltip}
                          onMouseEnter={() => focus(item, stats, bin, metric)}
                          onFocus={() => focus(item, stats, bin, metric)}
                        >
                          <title>{tooltip}</title>
                          {outliers && (
                            <path
                              d={clippedOutlierPath(
                                stats.outliers,
                                cx,
                                y,
                                lo,
                                hi,
                              )}
                              stroke={item.color}
                              strokeWidth="1.4"
                              opacity=".14"
                            />
                          )}
                          <line
                            x1={cx}
                            x2={cx}
                            y1={y(stats.p05)}
                            y2={y(stats.p95)}
                            stroke={item.color}
                          />
                          {[stats.p05, stats.p95].map((v, i) => (
                            <line
                              key={i}
                              x1={cx - width * 0.3}
                              x2={cx + width * 0.3}
                              y1={y(v)}
                              y2={y(v)}
                              stroke={item.color}
                            />
                          ))}
                          <rect
                            x={cx - width * 0.4}
                            y={qtop}
                            width={width * 0.8}
                            height={Math.max(0.2, qbottom - qtop)}
                            fill={item.color}
                            fillOpacity=".6"
                            stroke={item.color}
                          />
                          <line
                            x1={cx - width * 0.4}
                            x2={cx + width * 0.4}
                            y1={y(stats.median)}
                            y2={y(stats.median)}
                            stroke="#e6edf2"
                            strokeWidth="1.5"
                          />
                          <rect
                            x={cx - width / 2}
                            y={top}
                            width={width}
                            height={bottom - top}
                            fill="transparent"
                          />
                        </g>
                      );
                    });
                  })}
                </g>
                <line
                  x1={left}
                  x2={right}
                  y1={bottom}
                  y2={bottom}
                  stroke="#7b91a0"
                />
                <text
                  x={(left + right) / 2}
                  y={bottom + 48}
                  textAnchor="middle"
                >
                  AB 星等 · 对干净注入源做 r={cohort.radius} px 孔径测光换算
                </text>
              </g>
            );
          },
        )}
        <text x={right} y={16} textAnchor="end">
          上方 SNR = F_GT / σ_ap · 共用本仿真的 Coadd σ
        </text>
      </svg>
      <div className="paired-readout" aria-live="polite">
        {hover ? (
          <>
            <strong style={{ color: hover.item.color }}>
              {hover.item.label}
            </strong>{" "}
            ·{" "}
            {hover.bin
              ? `${hover.bin.mag.toFixed(6)} AB · SNR ${hover.bin.snr.toFixed(3)}`
              : "空背景 · GT=0"}{" "}
            · n={hover.stats.n.toLocaleString()} · median=
            {number(hover.stats.median)} · mean={number(hover.stats.mean)} ·
            std={number(hover.stats.std)} · P5–P95=[{number(hover.stats.p05)},{" "}
            {number(hover.stats.p95)}] · 离群点 {hover.stats.outliers.length}
          </>
        ) : (
          "悬停或用 Tab 选择箱体，查看全量统计。"
        )}
      </div>
    </>
  );
}

function OperatorControl({ options, operator, onChange }: any) {
  if (options.length < 2) return null;
  return (
    <label className="row auxiliary-controls">
      测光方式
      <select
        aria-label="配对仿真测光方式"
        value={operator}
        onChange={(e) => onChange(e.target.value)}
      >
        {options.map((op: keyof typeof pairedOperatorLabels) => (
          <option key={op} value={op}>
            {pairedOperatorLabels[op]}
          </option>
        ))}
      </select>
    </label>
  );
}

function CohortChart({
  cohort,
  experiment,
  arms,
  range,
  options,
  operator,
  onOperator,
}: any) {
  const [hidden, setHidden] = useState<string[]>([]);
  const [rawRange, setRawRange] = useState([
    -5 * cohort.sigma_aperture,
    5 * cohort.sigma_aperture,
  ]);
  const [outliers, setOutliers] = useState(true);
  const [showDepth, setShowDepth] = useState(true);
  useEffect(() => {
    setRawRange([-5 * cohort.sigma_aperture, 5 * cohort.sigma_aperture]);
    setHidden([]);
  }, [cohort.id]);
  const active = visiblePairedSeries(cohort.series, arms, []).map(
    (s: any, i: number) => ({
      ...s,
      color:
        experiment.arm_colors?.[
          s.matched_arms.find((a: string) => arms.includes(a))
        ] ||
        (s.role === "coadd"
          ? "#9ba3aa"
          : s.role === "baseline"
            ? "#70b5ff"
            : color(i)),
    }),
  );
  if (!active.some((s: any) => !s.reference_control)) return null;
  const series = active.filter((s: any) => !hidden.includes(s.id));
  return (
    <ExpandableChart
      className="paired-chart"
      metric="paired-photometry"
      title={`${cohort.population_kind === "variable_magnitude_bins" ? "真实背景配对注入 · " + (cohort.measurement === "paired" ? "差分测光误差" : "总测光误差") : "配对仿真 · 孔径测光误差"} · ${cohort.band} / K${cohort.k}`}
      subtitle={
        cohort.population_kind === "variable_magnitude_bins"
          ? `${cohort.groups.toLocaleString()} 组 · 共 ${cohort.positions.toLocaleString()} 个配对位置，各星等箱样本数不同`
          : `${cohort.groups} 组 · 每档 ${cohort.positions.toLocaleString()} 个固定位置`
      }
    >
      {() => (
        <>
          {!!options.length && (
            <OperatorControl
              options={options}
              operator={operator}
              onChange={onOperator}
            />
          )}
          <div className="paired-legend arm-list">
            {active.map((s: any) => (
              <label key={s.id} style={{ color: s.color }} title={s.variant}>
                <input
                  type="checkbox"
                  checked={!hidden.includes(s.id)}
                  onChange={() =>
                    setHidden((old) =>
                      old.includes(s.id)
                        ? old.filter((id) => id !== s.id)
                        : [...old, s.id],
                    )
                  }
                />
                {s.label}
                {s.reference_control ? " · 固定对照" : ""}
              </label>
            ))}
          </div>
          <div className="row auxiliary-controls">
            <label>
              <input
                type="checkbox"
                checked={showDepth}
                onChange={(e) => setShowDepth(e.target.checked)}
              />
              本仿真 3σ
            </label>
            <label>
              <input
                type="checkbox"
                checked={outliers}
                onChange={(e) => setOutliers(e.target.checked)}
              />
              显示离群点
            </label>
            <label>
              Flux − GT{" "}
              <input
                aria-label="Paired flux minimum"
                type="number"
                step="any"
                value={rawRange[0]}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  if (Number.isFinite(v) && v < rawRange[1])
                    setRawRange([v, rawRange[1]]);
                }}
              />
              —
              <input
                aria-label="Paired flux maximum"
                type="number"
                step="any"
                value={rawRange[1]}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  if (Number.isFinite(v) && v > rawRange[0])
                    setRawRange([rawRange[0], v]);
                }}
              />
            </label>
            <button
              onClick={() =>
                setRawRange([
                  -5 * cohort.sigma_aperture,
                  5 * cohort.sigma_aperture,
                ])
              }
            >
              重置为 ±5σ
            </button>
          </div>
          <p className="muted paired-contract">
            {
              pairedOperatorLabels[
                operator as keyof typeof pairedOperatorLabels
              ]
            }{" "}
            · σ_ap={number(cohort.sigma_aperture)} · 3σ=
            {cohort.magnitude3sigma.toFixed(5)} AB · 箱体 Q25–Q75，中位数，须
            P5–P95。全部源参与统计，含未检出源与负通量；超出纵轴只裁剪显示。下排固定
            [−2, 2]。
          </p>
          <PairedPlot
            key={cohort.id}
            cohort={cohort}
            series={series}
            range={range}
            rawRange={rawRange}
            showDepth={showDepth}
            outliers={outliers}
          />
          <details className="paired-provenance">
            <summary>测光定义与数据来源</summary>
            <p>
              GT：{cohort.gt_definition}。横轴由实测孔径 GT 换算：m=
              {cohort.zeropoint}−2.5 log₁₀(F_GT)。
              {cohort.operator === "linear_r5" && (
                <>
                  每档横轴为逐源实测星等的中位数；相对误差逐源除以自身 GT。
                  原仿真按旧算子定标，不重新归一化源通量。
                </>
              )}
              {cohort.measurement === "paired"
                ? "有限星等使用 F_after−F_before−GT；∞ "
                : "有限星等使用注入后输出的 Flux−GT，未减去空背景输出；∞ "}
              使用同位置注入前背景。σ：
              {cohort.sigma_estimator}
              ，不沿用历史深度。固定对照来自该配对仿真；checkpoint
              跟随主区选择。
            </p>
            {cohort.operator === "linear_r5" && (
              <p>
                各档实测星等范围：
                {cohort.bins
                  .map(
                    (b: any) =>
                      `${b.mag.toFixed(3)} AB [${b.gt_magnitude_range[0].toFixed(3)}, ${b.gt_magnitude_range[1].toFixed(3)}]`,
                  )
                  .join("；")}
              </p>
            )}
            {series.map((s: any) => (
              <p key={s.id}>
                <strong>{s.label}</strong> · {s.variant}
                <br />
                {s.provenance.table}
                <br />
                SHA256 {s.provenance.table_sha256}
              </p>
            ))}
          </details>
        </>
      )}
    </ExpandableChart>
  );
}

export function PairedPhotometryCharts({
  experiment,
  k,
  band,
  arms,
  range,
  policy,
}: any) {
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState("");
  const [operator, setOperator] = useState("");
  const selectedArms = useRef(arms);
  selectedArms.current = arms;
  useEffect(() => {
    let live = true;
    let loading = false;
    let pending: string[] = arms;
    setData(null);
    setError("");
    const load = () => {
      if (loading) return;
      loading = true;
      return api(
        "/api/paired-photometry?" +
          new URLSearchParams({
            experiment: experiment.id,
            k: String(k),
            band,
          }),
      )
        .then((d) => {
          if (live) {
            setData(d);
            setError("");
            pending = d.unavailable?.map((s: any) => s.arm) ?? [];
          }
        })
        .catch((e) => {
          if (live) setError(String(e));
        })
        .finally(() => {
          loading = false;
        });
    };
    load();
    const timer = window.setInterval(() => {
      if (pending.some((arm) => selectedArms.current.includes(arm))) load();
    }, 15000);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, [experiment.id, JSON.stringify(experiment.arm_result_ids), k, band]);
  if (error) return <p className="error">配对测光图载入失败：{error}</p>;
  const cohorts = data?.cohorts ?? [];
  const options = pairedOperatorOptions(cohorts);
  const selected = policy
    ? policy.split("_")[0] + "_r5"
    : selectedPairedOperator(cohorts, operator);
  const visible = cohorts.filter(
    (c: any) =>
      c.operator === selected &&
      (c.measurement || "after") === (policy?.split("_")[1] || "after"),
  );
  return (
    <div className="paired-chart-grid">
      {!data && (
        <p className="muted" role="status">
          正在加载配对仿真测光图…
        </p>
      )}
      {!!data?.unavailable?.filter((s: any) => arms.includes(s.arm)).length && (
        <p className="muted">
          以下选择没有本组已审核的配对仿真，未绘制：
          {data.unavailable
            .filter((s: any) => arms.includes(s.arm))
            .map((s: any) => s.label)
            .join("；")}
        </p>
      )}
      {!!cohorts.length && !visible.length && (
        <>
          <OperatorControl
            options={options}
            operator={selected}
            onChange={setOperator}
          />
          <p className="muted" role="status">
            所选测光方式尚无已保存的数据。可切换到其他测光方式查看。
          </p>
        </>
      )}
      {visible.map((cohort: any) => (
        <CohortChart
          key={`${cohort.id}:${experiment.id}`}
          cohort={cohort}
          experiment={experiment}
          arms={arms}
          range={range}
          options={policy ? [] : options}
          operator={selected}
          onOperator={setOperator}
        />
      ))}
    </div>
  );
}
