import { catalogPoint } from "./viewport.js";
import { visibleSource } from "./source-inspection.js";

type Source = {
  X_IMAGE: number;
  Y_IMAGE: number;
  MAG_APER?: number;
  injected_source?: boolean;
  eval_subset?: string;
  fp?: boolean;
  fp_retained?: boolean;
  sam_detection?: boolean;
  major?: number;
  minor?: number;
  theta?: number;
};

type Props = {
  pixels: { shape: number[]; box: number[]; stride: number };
  overlay?: {
    truth?: Source[];
    catalogs?: Source[];
    aperture_radius_pixels?: number;
  };
  showTruth?: boolean;
  showTP?: boolean;
  showFP?: boolean;
  showExcluded?: boolean;
  magRange?: number[] | null;
  highlightBox?: number[];
};

/** Keep catalog geometry separate from the native-resolution science raster. */
export function ImageOverlay({
  pixels,
  overlay,
  showTruth,
  showTP,
  showFP,
  showExcluded,
  magRange,
  highlightBox,
}: Props) {
  const [height, width] = pixels.shape;
  const { stride } = pixels;
  const visible = (row: Source) => visibleSource(row, magRange);
  // Catalogs use FITS 1-based centers; the raster is displayed bottom-to-top.
  const center = (row: Source) =>
    catalogPoint(row.X_IMAGE, row.Y_IMAGE, pixels);
  return (
    <svg
      className="science-overlay"
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      {highlightBox && (
        <rect
          data-marker="training-crop"
          x={(highlightBox[0] - pixels.box[0]) / stride}
          y={
            height -
            (highlightBox[1] + highlightBox[3] - pixels.box[1]) / stride
          }
          width={highlightBox[2] / stride}
          height={highlightBox[3] / stride}
          fill="none"
          stroke="#ffc85a"
          strokeWidth={1.5}
          vectorEffect="non-scaling-stroke"
        />
      )}
      {showTruth &&
        overlay?.truth?.filter(visible).map((row, index) => {
          const [cx, cy] = center(row);
          return (
            <circle
              key={index}
              data-marker="truth"
              cx={cx}
              cy={cy}
              r={(overlay?.aperture_radius_pixels ?? 4.5) / stride}
              fill="none"
              stroke={
                row.eval_subset === "weak_close_snr_le5"
                  ? "#ef75ce"
                  : row.eval_subset === "other_snr_le5"
                    ? "#ffd25b"
                    : "#50dcff"
              }
              strokeWidth={1.25}
              vectorEffect="non-scaling-stroke"
            />
          );
        })}
      {overlay?.catalogs?.map((row, index) => {
        if (
          !visible(row) ||
          (!row.fp && !showTP) ||
          (row.fp_retained && !showFP) ||
          (row.fp && !row.fp_retained && !showExcluded)
        )
          return null;
        const [cx, cy] = center(row);
        const r = 2 / stride;
        if (row.sam_detection) {
          return (
            <g key={index} data-marker="sam-detection" fill="none" stroke="#50dcff">
              {[row.major, row.minor, row.theta].every(Number.isFinite) && (
                <ellipse cx={cx} cy={cy} rx={Math.max(Math.abs(row.major!), 1) / stride}
                  ry={Math.max(Math.abs(row.minor!), 1) / stride}
                  transform={`rotate(${-row.theta! * 180 / Math.PI} ${cx} ${cy})`}
                  opacity={0.72} vectorEffect="non-scaling-stroke" />
              )}
              <path d={`M ${cx - r} ${cy} H ${cx + r} M ${cx} ${cy - r} V ${cy + r}`}
                vectorEffect="non-scaling-stroke" />
            </g>
          );
        }
        const kind = !row.fp ? "tp" : row.fp_retained ? "fp" : "excluded";
        return (
          <path
            key={index}
            data-marker={kind}
            d={`M ${cx - r} ${cy} H ${cx + r} M ${cx} ${cy - r} V ${cy + r}`}
            fill="none"
            stroke={
              kind === "tp" ? "#53df83" : kind === "fp" ? "#ff5f69" : "#a7afb4"
            }
            strokeWidth={1.25}
            vectorEffect="non-scaling-stroke"
          />
        );
      })}
    </svg>
  );
}
