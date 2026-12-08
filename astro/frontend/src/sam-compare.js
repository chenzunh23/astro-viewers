/* Run controls are separate from the tile/band, viewport and mask layers. */
export function comparisonChoices(panels, models) {
  const runs = new Map(), inputs = new Map(), descriptors = new Map();
  for (const [id, panel] of Object.entries(panels ?? {})) {
    // Old catalogs encode input and run in the arm ID; new ones tag both.
    const parsed = id.match(/^(.*)-(sam|coadd|noisy)-(original|mock)$/);
    const run = panel.run_key ?? parsed?.[1];
    const variant = panel.input_variant ?? parsed?.[2];
    const source = panel.input_source ?? parsed?.[3];
    if (!run || !variant || !source) continue;
    const input = `${variant}-${source}`;
    const label = panel.run_label ?? models?.[id]?.replace(/ · (原观测|Half coadd|Noisy · group 00)( \+ mock)?$/, "") ?? run;
    runs.set(run, label);
    const inputLabel = { sam: "观测", coadd: "Half coadd", noisy: "Noisy · group 00" }[variant] ?? variant;
    inputs.set(input, inputLabel + (source === "mock" ? " + mock" : ""));
    descriptors.set(id, { run, input });
  }
  return { runs: [...runs], inputs: [...inputs], descriptors };
}

export function comparisonSelection(choices, { input, mode, hidden, focus }) {
  const activeInput = choices.inputs.some(([id]) => id === input) ? input : choices.inputs[0]?.[0];
  const available = new Set([...choices.descriptors.values()].filter(p => p.input === activeInput).map(p => p.run));
  const activeFocus = available.has(focus) ? focus : available.values().next().value;
  const ids = [...choices.descriptors].filter(([, p]) => p.input === activeInput &&
    (mode === "single" ? p.run === activeFocus : !hidden.includes(p.run))).map(([id]) => id);
  return { activeInput, activeFocus, available, ids };
}
