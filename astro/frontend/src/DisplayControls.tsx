import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  adjustmentDomain,
  brightnessLimits,
  brightnessPosition,
  contrastLimits,
  contrastPosition,
  displayWindow,
  normalizeLimits,
  windowLimits,
} from "./display-window.js";

// Keep the existing bookmark schema: contrast is the ZScale parameter and the
// optional low/high strings hold explicit display cuts, including B&C edits.
export type Display = {
  contrast: number;
  low: string;
  high: string;
  stretch: string;
  range?: "zscale" | "full";
  invert?: boolean;
};
export const initialDisplay: Display = {
  contrast: 0.25,
  low: "",
  high: "",
  stretch: "linear",
  invert: false,
};

type Props = {
  value: Display;
  onChange: (value: Display) => void;
  effectiveLimits?: readonly number[];
  adjustmentBounds?: readonly number[];
  fullRangeLimits?: readonly number[];
  disabled?: boolean;
  defaults?: Display;
};

const format = (value: number) => Number(value.toPrecision(6)).toString();
const rangeKeys = new Set([
  "ArrowLeft",
  "ArrowRight",
  "ArrowUp",
  "ArrowDown",
  "Home",
  "End",
  "PageUp",
  "PageDown",
]);

function WindowNumber({
  label,
  value,
  positive = false,
  disabled,
  onCommit,
}: {
  label: string;
  value: number;
  positive?: boolean;
  disabled: boolean;
  onCommit: (value: number) => void;
}) {
  const [draft, setDraft] = useState(String(value));
  const focused = useRef(false);
  useEffect(() => {
    if (!focused.current) setDraft(String(value));
  }, [value]);
  const parsed = Number(draft);
  const valid =
    draft.trim() !== "" && Number.isFinite(parsed) && (!positive || parsed > 0);
  const commit = () => {
    if (valid) {
      onCommit(parsed);
      setDraft(String(parsed));
    } else setDraft(String(value));
  };
  return (
    <input
      aria-label={label}
      aria-invalid={!valid}
      inputMode="decimal"
      disabled={disabled}
      value={draft}
      title="Enter a number; press Enter or leave the field to apply. Escape cancels."
      onFocus={() => {
        focused.current = true;
      }}
      onChange={(event) => setDraft(event.target.value)}
      onBlur={() => {
        focused.current = false;
        commit();
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          commit();
        }
        if (event.key === "Escape") {
          event.preventDefault();
          setDraft(String(value));
        }
      }}
    />
  );
}

export function DisplayControls({
  value,
  onChange,
  effectiveLimits,
  adjustmentBounds,
  fullRangeLimits,
  disabled = false,
  defaults = initialDisplay,
}: Props) {
  const ticksId = useId();
  const ready =
    !disabled &&
    !!effectiveLimits?.every(Number.isFinite) &&
    effectiveLimits.length >= 2;
  const cuts = normalizeLimits(effectiveLimits);
  const currentWindow = displayWindow(cuts);
  const fullRange = fullRangeLimits ?? adjustmentBounds;
  // A stable overview is supplied by the image panel/reference arm. Freeze it
  // for the entire pointer or keyboard gesture, even if props change meanwhile.
  const domain = useMemo(
    () => adjustmentDomain(adjustmentBounds, cuts),
    [adjustmentBounds?.join(","), cuts.join(",")],
  );
  const gesture = useRef<{
    domain: ReturnType<typeof adjustmentDomain>;
    cuts: number[];
  } | null>(null);
  const [activeDomain, setActiveDomain] = useState<ReturnType<
    typeof adjustmentDomain
  > | null>(null);
  const sliderDomain = activeDomain ?? domain;
  const update = (patch: Partial<Display>) => onChange({ ...value, ...patch });
  const autoZScale = { low: "", high: "", range: undefined };
  const setCuts = (limits: number[]) =>
    update({ low: String(limits[0]), high: String(limits[1]) });
  const startGesture = () => {
    if (gesture.current) return;
    gesture.current = { domain, cuts };
    setActiveDomain(domain);
  };
  const endGesture = () => {
    gesture.current = null;
    setActiveDomain(null);
  };
  const sliderEvents = {
    onPointerDown: (event: React.PointerEvent<HTMLInputElement>) => {
      startGesture();
      event.currentTarget.setPointerCapture(event.pointerId);
    },
    onPointerUp: endGesture,
    onPointerCancel: endGesture,
    onLostPointerCapture: endGesture,
    onBlur: endGesture,
    onKeyDown: (event: React.KeyboardEvent<HTMLInputElement>) => {
      if (rangeKeys.has(event.key)) startGesture();
    },
    onKeyUp: (event: React.KeyboardEvent<HTMLInputElement>) => {
      if (rangeKeys.has(event.key)) endGesture();
    },
  };

  return (
    <div className="display-controls">
      <div className="display-window-controls">
        <label title="Move the display window without changing its width. Right is brighter.">
          Brightness
          <input
            aria-label="Brightness"
            aria-valuetext={`Display center ${format(currentWindow.center)}`}
            type="range"
            min="0"
            max="1"
            step="0.001"
            disabled={!ready}
            value={brightnessPosition(cuts, sliderDomain)}
            {...sliderEvents}
            onChange={(event) => {
              const snapshot = gesture.current ?? { domain, cuts };
              setCuts(
                brightnessLimits(
                  snapshot.cuts,
                  +event.target.value,
                  snapshot.domain,
                ),
              );
            }}
          />
        </label>
        <label>
          Center
          <WindowNumber
            label="Display center"
            disabled={!ready}
            value={currentWindow.center}
            onCommit={(center) =>
              setCuts(windowLimits(center, currentWindow.width))
            }
          />
        </label>
        <label title="Change the display window width on a logarithmic scale. Right increases contrast.">
          Contrast
          <input
            aria-label="Display contrast"
            aria-valuetext={`Display window width ${format(currentWindow.width)}`}
            type="range"
            min="0"
            max="1"
            step="0.001"
            disabled={!ready}
            value={contrastPosition(cuts, sliderDomain)}
            {...sliderEvents}
            onChange={(event) => {
              const snapshot = gesture.current ?? { domain, cuts };
              setCuts(
                contrastLimits(
                  snapshot.cuts,
                  +event.target.value,
                  snapshot.domain,
                ),
              );
            }}
          />
        </label>
        <label>
          Width
          <WindowNumber
            label="Display window width"
            positive
            disabled={!ready}
            value={currentWindow.width}
            onCommit={(width) =>
              setCuts(windowLimits(currentWindow.center, width))
            }
          />
        </label>
      </div>
      <div className="display-cut-controls">
        <label>
          Min
          <input
            aria-label="Display minimum"
            inputMode="decimal"
            value={value.low}
            placeholder={ready ? format(cuts[0]) : "auto"}
            onChange={(event) => update({ low: event.target.value })}
          />
        </label>
        <label>
          Max
          <input
            aria-label="Display maximum"
            inputMode="decimal"
            value={value.high}
            placeholder={ready ? format(cuts[1]) : "auto"}
            onChange={(event) => update({ high: event.target.value })}
          />
        </label>
        <label>
          Stretch
          <select
            aria-label="Stretch"
            value={value.stretch}
            onChange={(event) => update({ stretch: event.target.value })}
          >
            <option>linear</option>
            <option>asinh</option>
            <option>log</option>
          </select>
        </label>
        <label title="Reverse only the image intensity mapping; masks, source markers and pixel values are unchanged.">
          <input
            aria-label="Invert image"
            type="checkbox"
            checked={Boolean(value.invert)}
            onChange={(event) => update({ invert: event.target.checked })}
          />
          反色 / Invert
        </label>
        <button
          title="Recompute automatic cuts with the current ZScale contrast; keep the stretch."
          onClick={() => update(autoZScale)}
        >
          Auto ZScale
        </button>
        <button
          disabled={!ready || !fullRange}
          title="Use the overview pixel minimum and maximum as display cuts."
          onClick={() => setCuts(normalizeLimits(fullRange))}
        >
          Full range
        </button>
        <button
          title={defaults.range === "full" ? "Restore full-range cuts and linear stretch." :
            "Restore automatic ZScale cuts, ZScale contrast 0.25, and linear stretch."}
          onClick={() => onChange({ ...defaults })}
        >
          Reset display
        </button>
      </div>
      <details className="zscale-controls">
        <summary>ZScale contrast</summary>
        <label>
          ZScale contrast
          <input
            aria-label="ZScale contrast value"
            type="number"
            min="0.001"
            max="1000"
            step="any"
            value={value.contrast}
            onChange={(event) => {
              const contrast = event.target.valueAsNumber;
              if (
                Number.isFinite(contrast) &&
                contrast >= 0.001 &&
                contrast <= 1000
              )
                update({ contrast, ...autoZScale });
            }}
          />
        </label>
        <input
          aria-label="Logarithmic ZScale contrast"
          type="range"
          min="-3"
          max="3"
          step="0.01"
          value={Math.log10(value.contrast)}
          list={ticksId}
          onChange={(event) =>
            update({ contrast: 10 ** +event.target.value, ...autoZScale })
          }
        />
        <datalist id={ticksId}>
          {[-3, -2, -1, 0, 1, 2, 3].map((exponent) => (
            <option key={exponent} value={exponent} label={`10^${exponent}`} />
          ))}
        </datalist>
        <small>
          Estimates automatic cuts. Brightness and display contrast above adjust
          the visible window directly.
        </small>
      </details>
    </div>
  );
}
