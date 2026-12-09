type Counts = {
  designed: number; rendered: number; positive: number; absent: number;
  ignore: number; no_window: number; no_positive: number; never: number;
  layer: number; layer_absent: number; classes: Record<string, number[]>;
};

export function InjectionCounts({ counts: c, band }: { counts: Counts; band: string }) {
  return <section className="chart-card" aria-label="注入与训练正例计数">
    <h3>{band} · 注入与训练正例</h3>
    <p>设计 <strong>{c.designed}</strong> · 已注入 <strong>{c.rendered}</strong> ·
      已入训练正例 <strong>{c.positive}</strong> · 已注入、未入正例 <strong>{c.rendered-c.positive}</strong> · 未渲染 {c.absent}</p>
    <table><thead><tr><th>本波段类别</th><th>已注入</th><th>已入正例</th><th>已注入、未入正例</th><th>当前图层</th></tr></thead>
      <tbody>{Object.entries(c.classes).map(([name,[total,positive,layer]]) =>
        <tr key={name}><th scope="row">{name}</th><td>{total}</td><td>{positive}</td><td>{total-positive}</td><td>{layer}</td></tr>
      )}<tr><th scope="row">未渲染（仅设计位置）</th><td>—</td><td>—</td><td>—</td><td>{c.layer_absent}</td></tr></tbody>
    </table>
    <p>未入正例原因：ignore {c.ignore} · 无训练网格窗口 {c.no_window} · 有窗口但未写成正例 {c.no_positive}。</p>
    <p className="muted">当前图层 {c.layer} 个源；按源 ID 去重，不按窗口次数计算，不随显示星等或缩放改变。
      本波段已注入且在所有波段均未入正例：{c.never}（是子集，不额外相加）。青色是普通定位环，黄橙色是本波段 ignore；颜色不代表训练资格。</p>
  </section>;
}
