import React from "react";
import { color } from "./Plots";

export function ChartLegend({ series }: { series: any[] }) {
  if (!series.length) return null;
  return (
    <ul className="chart-legend" aria-label="图例">
      {series.map((s, i) => (
        <li key={s.id} data-arm={s.model}>
          <i aria-hidden="true" style={{ background: s.color || color(i) }} />
          <span>{s.label}</span>
        </li>
      ))}
    </ul>
  );
}
