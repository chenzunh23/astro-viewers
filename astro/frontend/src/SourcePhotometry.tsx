import { forcedMagnitude } from "./source-inspection.js";

export function SourcePhotometry({ source }: { source: any }) {
  const { truth, forced, blind, kind, radius } = source;
  const flux = (v: any) => (Number.isFinite(v) ? v.toExponential(5) : "—");
  const mag = (v: any) => (Number.isFinite(v) ? v.toFixed(3) : "—");
  const injected = Number.isFinite(truth?.INJECTED_FLUX);
  const hasSnr = Number.isFinite(truth?.SNR);
  if (blind?.sam_detection) {
    return (
      <>
        <strong>{kind} #{blind.detection_id}</strong>
        <div>FITS x, y: {mag(blind.X_IMAGE)}, {mag(blind.Y_IMAGE)}</div>
        <div>Ordinal expectation: {mag(blind.score)}</div>
        <div>Pred IoU: {mag(blind.mask_pred_iou)} · Stability: {mag(blind.mask_stability)}</div>
        <div>Mask 面积: {Number.isFinite(blind.mask_area) ? blind.mask_area : "—"} px²</div>
      </>
    );
  }
  return (
    <>
      <strong>
        {kind} ·{" "}
        {truth ? `GT ${truth.truth_index}` : `Detection ${blind?.detection_id}`}
        {radius != null && ` · r=${radius} px`}
      </strong>
      <table>
        <thead>
          <tr>
            <th>测光</th>
            <th>Flux</th>
            <th>AB mag</th>
            {hasSnr && <th>SNR</th>}
          </tr>
        </thead>
        <tbody>
          {truth && (
            <tr data-photometry="truth">
              <td>{injected ? "注入总量" : "GT"}</td>
              <td>
                {flux(injected ? truth.INJECTED_FLUX : truth.FLUX_APER)}
                {injected && ` ${truth.INJECTED_FLUX_UNIT}`}
              </td>
              <td>{mag(truth.MAG_APER)}</td>
              {hasSnr && <td>{truth.SNR.toFixed(2)}</td>}
            </tr>
          )}
          {forced && (
            <tr data-photometry="forced">
              <td>Forced</td>
              <td>{flux(forced.forced_flux)}</td>
              <td>{mag(forcedMagnitude(forced, truth))}</td>
              {hasSnr && <td>—</td>}
            </tr>
          )}
          {blind && (
            <tr data-photometry="blind">
              <td>Detection</td>
              <td>{flux(blind.FLUX_APER)}</td>
              <td>{mag(blind.MAG_APER)}</td>
              {hasSnr && <td>—</td>}
            </tr>
          )}
        </tbody>
      </table>
      {hasSnr && (
        <div>
          {truth.SNR_KIND === "group" ? "组内联合 SNR" : "孤立模板 SNR"}
          {truth.eval_subset === "weak_close_snr_le5" && " · 近邻弱源 · Ignore"}
          {truth.eval_subset === "other_snr_le5" && " · Ignore"}
        </div>
      )}
      {Number.isFinite(forced?.fractional_error) && (
        <div>Forced ΔF/F = {(100 * forced.fractional_error).toFixed(2)}%</div>
      )}
      {forced && !(forced.forced_flux > 0) && (
        <div>Forced flux ≤ 0：无有限 AB 星等</div>
      )}
    </>
  );
}
