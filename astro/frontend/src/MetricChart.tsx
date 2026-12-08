import React, { useState } from "react";
import { ScientificPlot } from "./Plots";
import { ExpandableChart } from "./ExpandableChart";
import { ChartLegend } from "./ChartLegend";

const fmt = (v: number) => (Number.isFinite(v) ? v.toFixed(3) : "—");

export function MetricChart({ title, high, half, k, ...plot }: any) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  return (
    <ExpandableChart
      title={title}
      subtitle={`${high} / ${half}`}
      metric={plot.metric}
      className="metric-card"
      legend={<ChartLegend series={plot.series} />}
    >
      {(enlarged) => (
        <>
          <ScientificPlot {...plot} compact={!enlarged} />
          <details
            className="depth-details"
            open={detailsOpen}
            onToggle={(e) => setDetailsOpen(e.currentTarget.open)}
          >
            <summary>
              {high} / {half} 数值 · K={k}
            </summary>
            <div className="metric-table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Arm / readable tag</th>
                    <th>{high}</th>
                    <th>{half}</th>
                  </tr>
                </thead>
                <tbody>
                  {plot.series.map((s: any) => (
                    <tr key={s.id} data-arm={s.model}>
                      <td>{s.label}</td>
                      <td data-depth-level="90">{fmt(s.depth)}</td>
                      <td data-depth-level="50">{fmt(s.depth50)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </ExpandableChart>
  );
}
