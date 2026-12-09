import React, {
  useCallback,
  useEffect,
  useState,
  useRef,
  useMemo,
} from "react";
import { createRoot } from "react-dom/client";
import { api, jsonResource, viewerUrl } from "./transport";
import { formalDepth90 } from "./legacy/depth.js";
import { SamConfig } from "./SamConfig";
import { InjectionCounts } from "./InjectionCounts";
import { SamImagePanel } from "./SamImagePanel";
import { comparisonChoices, comparisonSelection } from "./sam-compare.js";
import { curveMetrics, firstDownwardCrossing } from "./depth-metrics";
import { ScientificPlot, color } from "./Plots";
import { CountPlot } from "./CountPlot";
import { PairedPhotometryCharts } from "./PairedPhotometry";
import { MetricChart } from "./MetricChart";
import { ExpandableChart } from "./ExpandableChart";
import { ChartLegend } from "./ChartLegend";
import {
  ImagePanel,
  DisplayControls,
  DisplayLink,
  initialDisplay,
} from "./ImagePanel";
import "./style.css";
import { RegistryLibrary, useRegistry } from "./RegistryLibrary";
import { NavigationProvider } from "./NavigationLink";
import { TrainingBrowser } from "./TrainingBrowser";
import { GroupedVisual } from "./GroupedVisual";
import { ModelSidebar, useModelNavigation } from "./ModelSidebar";
import {
  ComparisonEditor,
  SavedComparisons,
  useComparisons,
} from "./Comparisons";
import { modelRows, orderedModels } from "./model-navigation";
const initial = new URLSearchParams(location.hash.slice(1));
function ViewerProviders({ scope, enabled, displayLink, children }: any) {
  return (
    <NavigationProvider scope={scope} enabled={enabled}>
      <DisplayLink.Provider value={displayLink}>
        {children}
      </DisplayLink.Provider>
    </NavigationProvider>
  );
}
function App() {
  const restore = useRef<any>(null);
  const registry = useRegistry();
  const comparisons = useComparisons();
  const [editingComparison, setEditingComparison] = useState<any>(null);
  const [modelFilters, setModelFilters] = useState<any>({});
  const [focusStep, setFocusStep] = useState<number | null>(
    initial.get("step") ? Number(initial.get("step")) : null,
  );
  const [reportRoute, setReportRoute] = useState({
    view: initial.get("library_view") || "matrix",
    id: initial.get("report") || "",
    checkpoint: initial.get("report_checkpoint") || "",
  });
  const [experimentRevision, setExperimentRevision] = useState(0);
  const modelNavigation = useModelNavigation();
  const models = useMemo(() => modelRows(registry.data), [registry.data]);
  const ordered = orderedModels(
    models,
    modelNavigation.preferences,
    "",
    "",
    modelNavigation.sortMode,
  );
  const registryPresentation = registry.data
    ? { ...registry.data, models: ordered }
    : null;
  function selectModel(model: string, step?: number) {
    setFocusStep(step ?? null);
    setRegistryModel(model);
    setReportRoute((old) => ({ ...old, id: "", checkpoint: "" }));
    try {
      localStorage.setItem("astro-viewer.selected-model", model);
    } catch {
      /* session-only */
    }
  }
  const [registryModel, setRegistryModel] = useState(() => {
    try {
      return (
        (initial.get("model") ? "#" + initial.get("model") : null) ??
        localStorage.getItem("astro-viewer.selected-model") ??
        "h2-blue8-injection"
      );
    } catch {
      return "h2-blue8-injection";
    }
  });
  useEffect(() => {
    const alias = registry.data?.model_aliases?.[registryModel];
    if (alias) {
      setRegistryModel(alias);
      return;
    }
    if (registryModel.startsWith("#") && models.length) {
      const m = models.find(
        (m: any) =>
          m.model_no === Number(registryModel.slice(1)) ||
          m.previous_model_numbers?.includes(Number(registryModel.slice(1))),
      );
      if (m) setRegistryModel(m.id);
    }
  }, [models, registryModel, registry.data]);
  const [facets, setFacets] = useState<any[]>([]);
  const [legacyLibrary, setLegacyLibrary] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try {
      return localStorage.getItem("astro-viewer.sidebar-collapsed") === "true";
    } catch {
      return false;
    }
  });
  function toggleSidebar() {
    const next = !sidebarCollapsed;
    setSidebarCollapsed(next);
    try {
      localStorage.setItem("astro-viewer.sidebar-collapsed", String(next));
    } catch {
      // Private browsers may disable storage; the current page still works.
    }
  }
  const [catalog, setCatalog] = useState<any>(null),
    [experiment, setExperiment] = useState<any>(null),
    [id, setId] = useState(initial.get("experiment") || ""),
    [query, setQuery] = useState("");
  const [tab, setTab] = useState(
      initial.get("view") === "training"
        ? "training"
        : initial.get("view") === "data"
          ? "raw"
          : initial.get("tab") || "images",
    ),
    [k, setK] = useState(8),
    [band, setBand] = useState("all"),
    [arms, setArms] = useState<string[]>([]),
    [group, setGroup] = useState("0");
  const [showConfidence, setShowConfidence] = useState(false);
  const modelTab = useRef(["raw", "training"].includes(tab) ? "library" : tab);
  useEffect(() => {
    if (!["raw", "training"].includes(tab)) modelTab.current = tab;
  }, [tab]);
  const [data, setData] = useState<any>({}),
    [panels, setPanels] = useState<any>({}),
    [truth, setTruth] = useState<any>(null),
    [error, setError] = useState("");
  const [samMode, setSamMode] = useState("compare");
  const [samHidden, setSamHidden] = useState<string[]>([]);
  const [samFocus, setSamFocus] = useState("");
  const [samInput, setSamInput] = useState("");
  const samComparison = experiment?.kind === "sam" && Boolean(experiment?.sam_config?.comparison);
  const samChoices = useMemo(() => comparisonChoices(experiment?.groups_data?.[group]?.panels,
    experiment?.models), [experiment, group]);
  const samSelection = comparisonSelection(samChoices, { input: samInput, mode: samMode,
    hidden: samHidden, focus: samFocus });
  const visiblePanels = samComparison ? Object.fromEntries(samSelection.ids.filter(key => panels[key])
    .map(key => [key, panels[key]])) : panels;
  const [policyChoice, setPolicyChoice] = useState({
    experiment: "",
    policy: "",
  });
  const photometryPolicy =
    policyChoice.experiment === experiment?.id
      ? policyChoice.policy
      : experiment?.default_photometry_policy || "linear_after";
  const photometryVariant = experiment?.photometry_policies?.[photometryPolicy];
  const [linked, setLinked] = useState(true),
    [display, setDisplay] = useState(initialDisplay),
    [showSeg, setShowSeg] = useState(false),
    [showTruth, setShowTruth] = useState(true),
    [showFP, setShowFP] = useState(true),
    [showTP, setShowTP] = useState(true),
    [showExcluded, setShowExcluded] = useState(false),
    [showTruthImage, setShowTruthImage] = useState(true),
    [imageMagRange, setImageMagRange] = useState([20, 40]);
  const [navigationLinked, setNavigationLinked] = useState(true);
  const [rawNavigationLinked, setRawNavigationLinked] = useState(false);
  const navigationScope = JSON.stringify(
    tab === "images" ? [tab, id, group, k] : tab === "raw" ? [tab] : [tab, id],
  );
  const [depth, setDepth] = useState(true),
    [showHalf, setShowHalf] = useState(true),
    [plus, setPlus] = useState(false),
    [side, setSide] = useState(true),
    [range, setRange] = useState([27, 34]),
    [boxRange, setBoxRange] = useState([-2, 2]);
  const [rawRoot, setRawRoot] = useState(initial.get("root") || "JWST-3293"),
    [rawPath, setRawPath] = useState(initial.get("path") || ""),
    [rawList, setRawList] = useState<any>(null),
    [rawImages, setRawImages] = useState<any[]>([]),
    [full, setFull] = useState<string[]>([]);
  useEffect(() => {
    if (!registry.data) return;
    if (tab === "library") {
      if (
        !registryModel ||
        registry.data.models.some((m: any) => m.id === registryModel)
      )
        modelNavigation.visit(
          `model:${registryModel}`,
          registryModel ? [registryModel] : [],
        );
      return;
    }
    if (["raw", "training"].includes(tab)) {
      modelNavigation.visit(`view:${tab}`, []);
      return;
    }
    if (!experiment || experiment.id !== id) return;
    const ids = experiment.registry_result_ids || [];
    const used = registry.data.results
      .filter((r: any) => ids.includes(r.id))
      .map((r: any) => r.model_id);
    if (used.length) {
      modelNavigation.visit(`comparison:${experiment.id}`, used);
    }
  }, [experiment, registry.data, tab, registryModel, id]);
  const [runInfo, setRunInfo] = useState<any>(null),
    [notice, setNotice] = useState("");
  const [displayReference, setDisplayReference] = useState("");
  const [referenceReport, setReferenceReport] = useState<any>(null);
  const displayCandidates: any[] =
    tab === "images"
      ? Object.values(visiblePanels).filter((p: any) => !!p.image_resource).map((p: any) => ({
          name: p.model,
          label: experiment?.models[p.model],
          resource: p.image_resource,
        }))
      : tab === "fullfield"
        ? (experiment?.fullfield || [])
            .filter((f: any) => full.includes(f.name))
            .map((f: any) => ({ ...f, label: f.name }))
        : tab === "raw"
          ? rawImages.map((f) => ({ ...f, label: f.name }))
          : [];
  if (
    tab === "images" &&
    showTruthImage &&
    truth?.image &&
    experiment?.groups_data?.[group]?.truth_image
  )
    displayCandidates.push({
      name: "truth",
      label: "Shared injected truth",
      resource: experiment.groups_data[group].truth_image,
    });
  const reference =
    displayCandidates.find((f) => f.name === displayReference) ||
    displayCandidates.find(
      (f) =>
        f.name === "coadd" ||
        f.name === `k${k}_coadd` ||
        f.name === experiment?.aperture_depth_reference_model,
    ) ||
    displayCandidates[0];
  const referenceKey = [
    id,
    tab,
    group,
    k,
    reference?.resource,
    reference?.name,
    display.contrast,
  ].join(":");
  const reportLimits = useCallback(
    (limits: number[], bounds: number[], adjustmentBounds: number[]) => {
      setReferenceReport((old: any) =>
        old?.key === referenceKey &&
        old.limits[0] === limits[0] &&
        old.limits[1] === limits[1] &&
        old.bounds?.join(",") === bounds?.join(",")
          ? old
          : { key: referenceKey, limits, bounds, adjustmentBounds },
      );
    },
    [referenceKey],
  );
  const sharedLimits =
    referenceReport?.key === referenceKey ? referenceReport.limits : null;
  const displayLink = {
    reference: reference?.name,
    limits: sharedLimits,
    report: reportLimits,
  };
  useEffect(() => {
    api("/api/catalog")
      .then((v) => {
        setCatalog(v);
      })
      .catch((e) => setError(String(e)));
  }, []);
  useEffect(() => {
    if (id || tab === "raw" || !catalog) return;
    const query = new URLSearchParams(location.search);
    const dataset = query.get("dataset") || "";
    const family = dataset.startsWith("hsc") ? "hsc" : dataset.replace(/^jwst_/, "");
    const patch = query.get("patch")?.replaceAll(",", "-");
    const prefix = patch && family ? `compare-sam-${family}-${patch}-` : null;
    setId(
      (prefix && catalog.experiments.find((entry: any) => entry.id.startsWith(prefix))?.id) ||
        catalog.default_experiment ||
        catalog.experiments.find(
          (x: any) =>
            x.experiment_id === "f115w-prefixquery-comparison-20260921" ||
            x.id.startsWith("f115w-prefixquery-comparison-20260921"),
        )?.id ||
        catalog.experiments[0]?.id ||
        "",
    );
  }, [catalog, id, tab]);
  useEffect(() => {
    if (!id) return;
    let live = true;
    setError("");
    setData({});
    setPanels({});
    setTruth(null);
    setExperiment(null);
    setRunInfo(null);
    api("/api/experiment?id=" + encodeURIComponent(id))
      .then((v) => {
        if (!live) return;
        setExperiment(v);
        if (v.sam_config?.comparison) {
          setTab("images");
          setShowSeg(true);
        }
        setK(v.default_k || v.ks?.[0] || 8);
        setBand("all");
        setGroup((previous) => v.kind === "sam" && v.groups?.includes(previous)
          ? previous
          : String(v.groups?.[0] ?? "0"));
        setArms(
          v.registry_result_ids?.length
            ? Object.keys(v.models || {})
            : v.models?.query_direct
              ? [
                  "coadd",
                  "query_direct",
                  "new_direct",
                  "old_coadd8",
                  "asteris",
                ].filter((x) => v.models[x])
              : v.sam_config?.comparison
                ? Object.keys(v.models || {}).filter(key => key.endsWith("-original"))
                : Object.keys(v.models || {}).slice(0, 5),
        );
        setFull(
          (v.fullfield || [])
            .filter(
              (x: any) =>
                x.name.includes("all168_coadd") ||
                x.name.includes("k32_query_direct") ||
                x.name === "k32_coadd",
            )
            .map((x: any) => x.name)
            .slice(0, 4),
        );
        const b =
          restore.current?.experiments?.[0] === v.id
            ? restore.current
            : v.saved_view_state;
        if (b && Object.keys(b).length) applyView(b, v);
        restore.current = null;
      })
      .catch((e) => setError(String(e)));
    return () => {
      live = false;
    };
  }, [id, experimentRevision]);
  useEffect(() => {
    const navigate = () => {
      const state = new URLSearchParams(location.hash.slice(1));
      if (state.get("tab") === "library")
        setReportRoute({
          view: state.get("library_view") || "matrix",
          id: state.get("report") || "",
          checkpoint: state.get("report_checkpoint") || "",
        });
      if (state.get("experiment")) setId(state.get("experiment")!);
      if (state.get("model")) {
        setRegistryModel("#" + state.get("model"));
        setFocusStep(state.get("step") ? Number(state.get("step")) : null);
      }
      if (state.get("view") === "training") {
        setTab("training");
      } else if (state.get("view") === "data" || state.get("tab") === "raw") {
        setTab("raw");
        if (state.get("root")) setRawRoot(state.get("root")!);
        setRawPath(state.get("path") || "");
      } else if (state.get("tab")) setTab(state.get("tab")!);
    };
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  const rangeKey = useRef("");
  useEffect(() => {
    if (!id.startsWith("comparison:") || !registry.data) return;
    let live = true;
    api("/api/experiment?id=" + encodeURIComponent(id))
      .then((v) => {
        if (live)
          setExperiment((old: any) =>
            old?.id === id && JSON.stringify(old) !== JSON.stringify(v)
              ? v
              : old,
          );
      })
      .catch((e) => {
        if (live) setError(String(e));
      });
    return () => {
      live = false;
    };
  }, [registry.data?.revision, id]);
  useEffect(() => {
    history.replaceState(
      null,
      "",
      "#" +
        new URLSearchParams(
          tab === "training"
            ? {
                ...Object.fromEntries(
                  new URLSearchParams(location.hash.slice(1)),
                ),
                view: "training",
              }
            : tab === "raw"
              ? { view: "data", root: rawRoot, path: rawPath }
              : tab === "library"
                ? {
                    tab,
                    model: String(
                      models.find((m: any) => m.id === registryModel)
                        ?.model_no ||
                        (registryModel.startsWith("#")
                          ? registryModel.slice(1)
                          : ""),
                    ),
                    ...(focusStep != null ? { step: String(focusStep) } : {}),
                    library_view: reportRoute.view,
                    ...(reportRoute.view === "reports"
                      ? {
                          report: reportRoute.id,
                          report_checkpoint: reportRoute.checkpoint,
                        }
                      : {}),
                  }
                : { experiment: id, tab },
        ),
    );
  }, [
    id,
    tab,
    rawRoot,
    rawPath,
    registryModel,
    focusStep,
    models,
    reportRoute,
  ]);
  useEffect(() => {
    if (!experiment?.statistics) return;
    let live = true;
    const resources = {
      ...(experiment.statistics[band] || experiment.statistics.all || {}),
      ...(photometryVariant
        ? { forced_boxplots: photometryVariant.forced_boxplots }
        : {}),
    };
    Promise.all(
      Object.entries(resources).map(async ([name, r]: any) => [
        name,
        await jsonResource(r),
      ]),
    )
      .then((items) => {
        if (live) {
          const d = Object.fromEntries(items);
          setData(d);
          if (rangeKey.current !== experiment.id + band)
            setRange(
              d.curves?.magnitude_range ||
                d.curves?.formal_curve_range || [27, 34],
            );
          rangeKey.current = experiment.id + band;
        }
      })
      .catch((e) => setError(String(e)));
    return () => {
      live = false;
    };
  }, [experiment, band, photometryVariant]);
  useEffect(() => {
    if (!experiment || tab !== "images") return;
    let live = true;
    setPanels({});
    setTruth(null);
    const g = (photometryVariant?.groups_data || experiment.groups_data)?.[
      group
    ];
    if (!g) return;
    Promise.all([
      g.truth ? jsonResource(g.truth) : Promise.resolve({}),
      Promise.all(
        Object.entries(g.panels || {})
          .filter(([, p]: any) => p.k === k && (samComparison || arms.includes(p.model)))
          .map(async ([key, p]: any) => [
            key,
            {
              ...p,
              ...(await jsonResource(
                p.metadata,
                experiment.kind === "sam" ? "selected-mask-quality-v1" : undefined,
              )),
              image_resource: p.image,
              segmentation_resource: p.segmentation,
            },
          ]),
      ),
    ])
      .then(([t, p]) => {
        if (live) {
          setTruth(t);
          setPanels(Object.fromEntries(p as any));
        }
      })
      .catch((e) => setError(String(e)));
    return () => {
      live = false;
    };
  }, [experiment, tab, k, group, arms.join(","), photometryVariant]);
  useEffect(() => {
    if (tab !== "raw") return;
    let live = true;
    api(
      "/api/raw?root=" +
        encodeURIComponent(rawRoot) +
        "&path=" +
        encodeURIComponent(rawPath),
    )
      .then((v) => {
        if (live) setRawList(v);
      })
      .catch((e) => setError(String(e)));
    return () => {
      live = false;
    };
  }, [tab, rawRoot, rawPath]);
  const selectedSeries = (name: string, metric?: string) =>
    Object.entries(data[name]?.series || {})
      .filter(([, s]: any) => s.k === k && arms.includes(s.model))
      .map(([key, s]: any) => ({
        ...s,
        id: key,
        label: experiment.models[s.model] || s.model,
        color:
          experiment.arm_colors?.[s.model] ||
          color(Object.keys(experiment.models).indexOf(s.model)),
        depth: formalDepth90(s, metric, data.summary, data.curves?.series)
          ?.absolute_depth,
        depth50: firstDownwardCrossing(
          s.rows,
          curveMetrics.find((m) => m.high === metric)?.field,
        ),
      }));
  const references = (experiment?.aperture_depths?.[band] || []).filter(
    (r: any) =>
      Number.isFinite(r.depth3) &&
      r.k === k &&
      arms.includes(r.model) &&
      (!experiment.aperture_depth_reference_model ||
        r.model === experiment.aperture_depth_reference_model),
  );
  const filtered = (catalog?.experiments || []).filter((x: any) =>
    [x.title, x.tag, x.date, x.family, x.id, ...(x.bands || [])]
      .join(" ")
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  const families = [
    ...new Set(
      filtered.map((x: any) => x.experiment_id || x.id.split("::")[0]),
    ),
  ];
  const toggle = (list: string[], value: string, set: (v: string[]) => void) =>
    set(
      list.includes(value) ? list.filter((x) => x !== value) : [...list, value],
    );
  function applyView(b: any, v: any) {
    if (b.k != null && v.ks?.includes(b.k)) setK(b.k);
    if (b.band) setBand(b.band);
    if (b.group != null) setGroup(b.group);
    if (b.display) setDisplay(b.display);
    if (b.visible_result_ids)
      setArms(
        Object.keys(v.models || {}).filter((a) =>
          b.visible_result_ids.includes(v.arm_result_ids?.[a]),
        ),
      );
    else if (b.arms)
      setArms(b.arms.filter((a: string) => a in (v.models || {})));
    if (b.range) {
      setRange(b.range);
      rangeKey.current = v.id + (b.band || "all");
    }
    if (b.boxRange) setBoxRange(b.boxRange);
    if (b.depth != null) setDepth(b.depth);
    if (b.plus != null) setPlus(b.plus);
    if (b.showHalf != null) setShowHalf(b.showHalf);
    if (b.side != null) setSide(b.side);
    if (b.full)
      setFull(
        b.full.flatMap((x: string) =>
          (v.fullfield || [])
            .filter((f: any) => f.name === x || f.resource === x)
            .map((f: any) => f.name),
        ),
      );
  }
  function currentView() {
    return {
      k,
      band,
      arms,
      visible_result_ids: experiment?.arm_result_ids
        ? arms.map((a) => experiment.arm_result_ids[a])
        : undefined,
      tab,
      group,
      display,
      full,
      range,
      boxRange,
      depth,
      plus,
      showHalf,
      side,
    };
  }
  function save() {
    setEditingComparison({
      doc: experiment.comparison || {
        name: experiment.title + " · K=" + k,
        result_ids: experiment.registry_result_ids || [],
        legacy_id: experiment.registry_result_ids?.length
          ? undefined
          : experiment.id,
      },
      viewState: currentView(),
    });
  }
  async function openComparison(doc: any) {
    try {
      const projected = await api(
        "/api/comparisons/open?id=" + encodeURIComponent(doc.id),
      );
      const items = projected.facets.length
        ? projected.facets
        : [{ id: doc.id + ":0", tag: doc.name }];
      setFacets(items);
      setId(items[Math.min(doc.facet || 0, items.length - 1)].id);
      setTab(
        ["results", "images", "fullfield"].includes(doc.view_state?.tab)
          ? doc.view_state.tab
          : "results",
      );
      setExperimentRevision((n) => n + 1);
    } catch (e) {
      setError(String(e));
    }
  }
  const runs = Array.from(
    new Set(
      (
        JSON.stringify(experiment?.provenance_summary || {}) +
        " " +
        JSON.stringify(experiment?.fullfield_provenance || {})
      ).match(/20\d{2}-\d{2}-\d{2}_\d{6}_[a-zA-Z0-9_.-]+/g) || [],
    ),
  ) as string[];
  return (
    <ViewerProviders
      scope={navigationScope}
      enabled={tab === "raw" ? rawNavigationLinked : navigationLinked}
      displayLink={displayLink}
    >
      {editingComparison && (
        <ComparisonEditor
          key={editingComparison.doc?.id || "new"}
          document={editingComparison.doc}
          data={registryPresentation}
          viewState={editingComparison.viewState}
          close={() => setEditingComparison(null)}
          saved={async (doc: any) => {
            await comparisons.refresh();
            await registry.refresh();
            await openComparison(doc);
            setNotice("比较已保存");
          }}
        />
      )}
      <header className="app-header">
        <button
          className="sidebar-toggle"
          onClick={toggleSidebar}
          aria-controls="experiment-library"
          aria-expanded={!sidebarCollapsed}
          aria-label={sidebarCollapsed ? "展开实验侧边栏" : "收起实验侧边栏"}
          title={sidebarCollapsed ? "展开实验侧边栏" : "收起实验侧边栏"}
        >
          <span aria-hidden="true">☰</span>
        </button>
        <div className="brand">
          <span className="orbit">◉</span> ASTRO <span>VIEWER</span>
          <small>v0.2.0</small>
        </div>
        <div className="header-note">
          Scientific results · numerical images · local artifacts
        </div>
        <nav className="primary-nav" aria-label="主导航">
          <button
            className={!["raw", "training"].includes(tab) ? "selected" : ""}
            aria-current={
              !["raw", "training"].includes(tab) ? "page" : undefined
            }
            onClick={() => setTab(modelTab.current)}
          >
            模型比较
          </button>
          <button
            className={tab === "raw" ? "selected" : ""}
            aria-current={tab === "raw" ? "page" : undefined}
            onClick={() => setTab("raw")}
          >
            原始数据 / FITS 库
          </button>
          <button
            className={tab === "training" ? "selected" : ""}
            aria-current={tab === "training" ? "page" : undefined}
            onClick={() => setTab("training")}
          >
            训练数据
          </button>
        </nav>
      </header>
      <aside id="experiment-library" hidden={sidebarCollapsed}>
        {tab === "training" ? (
          <>
            <div className="sidebar-label">TRAINING DATA REVIEW</div>
            <p>按训练集、band 和空间裁块浏览原始帧。</p>
            <p className="muted">
              标记保存在服务器，可撤销、导出，供后续人工复核和生成清洗索引。
            </p>
            <p className="muted">
              “已有诊断线索”包含之前定位的强亮结构位置，和本次新增标记分别记录。
            </p>
          </>
        ) : tab === "raw" ? (
          <>
            <div className="sidebar-label">数据目录</div>
            <div className="library">
              {catalog?.raw_roots.map((root: string) => (
                <button
                  key={root}
                  className={
                    rawRoot === root ? "experiment active" : "experiment"
                  }
                  onClick={() => {
                    setRawRoot(root);
                    setRawPath("");
                  }}
                >
                  {root}
                </button>
              ))}
            </div>
          </>
        ) : (
          <>
            {registry.data && (
              <>
                <button className="raw-entry" onClick={() => setTab("library")}>
                  ▦ 模型结果库
                </button>
                <ModelSidebar
                  models={models}
                  navigation={modelNavigation}
                  filters={modelFilters}
                  changeFilters={(next: any) => {
                    setModelFilters(next);
                    selectModel("");
                    setTab("library");
                  }}
                  selected={registryModel}
                  active={tab === "library"}
                  select={(model: string, step?: number) => {
                    setModelFilters({});
                    selectModel(model, step);
                    setTab("library");
                  }}
                  savedTags={registry.setTags}
                />
                <button
                  className="raw-entry"
                  onClick={() => setLegacyLibrary(!legacyLibrary)}
                >
                  {legacyLibrary ? "收起" : "展开"}历史实验入口
                </button>
              </>
            )}
            {(!registry.data || legacyLibrary) && (
              <>
                <div className="sidebar-label">
                  EXPERIMENT LIBRARY{" "}
                  <span>{catalog?.experiments.length || "…"}</span>
                </div>
                <input
                  className="search"
                  placeholder="搜索数据 / 模型 / 日期…"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  aria-label="Search experiments"
                />
                <div className="library">
                  {families.map((family: any) => {
                    const entries = filtered.filter(
                      (x: any) =>
                        (x.experiment_id || x.id.split("::")[0]) === family,
                    );
                    return (
                      <details
                        key={family}
                        open={
                          entries.some((x: any) => x.id === id) ||
                          entries.length === 1
                        }
                      >
                        <summary>
                          {entries[0].date} · {entries[0].sam_group_title || entries[0].title}
                          <small>
                            {entries.length > 1
                              ? `${entries.length} ${entries[0].kind === "sam" ? "小块" : "versions"}`
                              : entries[0].family}
                          </small>
                        </summary>
                        {entries.map((x: any) => (
                          <button
                            className={
                              x.id === id ? "experiment active" : "experiment"
                            }
                            key={x.id}
                            onClick={() => {
                              setId(x.id);
                              setTab(x.kind === "sam" ? "images" : "results");
                              setFacets([]);
                            }}
                          >
                            {x.tag || x.title}
                            {!!x.sampling_warnings?.length && (
                              <small className="sampling-warning-label">
                                错误的抽样分布结果
                              </small>
                            )}
                            <small>
                              {x.bands?.join(" / ")}{" "}
                              {x.ks?.length ? ` · K=${x.ks.join("/")}` : ""}
                            </small>
                          </button>
                        ))}
                      </details>
                    );
                  })}
                </div>
              </>
            )}
            <details className="saved">
              <summary>
                已保存比较 ·{" "}
                {comparisons.items.filter((c) => c.saved && !c.archived).length}
              </summary>
              <SavedComparisons
                compact
                items={comparisons.items}
                open={openComparison}
                edit={(doc: any) => setEditingComparison({ doc })}
                refresh={comparisons.refresh}
              />
            </details>
          </>
        )}
      </aside>
      <main className={sidebarCollapsed ? "sidebar-collapsed" : ""}>
        {error && (
          <div role="alert" className="error">
            {error}
            <button onClick={() => setError("")}>关闭</button>
          </div>
        )}
        {notice && (
          <div className="notice" onClick={() => setNotice("")}>
            {notice}
          </div>
        )}
        <div className="heading">
          <div>
            <div className="eyebrow">
              {tab === "training"
                ? "TRAINING DATA REVIEW"
                : tab === "raw"
                  ? "DATA EXPLORER"
                  : tab === "library"
                    ? "RESULT REGISTRY"
                    : tab === "visual"
                      ? "FIXED HSC VALIDATION"
                      : experiment?.date + " / " + experiment?.family}
            </div>
            <h1>
              {tab === "training"
                ? "训练数据查看与标记"
                : tab === "raw"
                  ? "原始数据 / FITS 库"
                  : tab === "library"
                    ? "模型、checkpoint 与测试结果"
                    : tab === "visual"
                      ? "分组图像验证"
                      : experiment?.title || "Loading library…"}
            </h1>
            <p>
              {tab === "training"
                ? "原始帧、时间参考与上下文对照；将疑似问题交给后续清洗复核。"
                : tab === "raw"
                  ? "浏览 Opus 上登记的 JWST、HSC、ZTF 数据和 FITS 文件。"
                  : tab === "library"
                    ? "按科学身份组织结果，按需要组合比较"
                    : tab === "visual"
                      ? "按模型和 checkpoint 查看同一帧池的分组推理"
                      : experiment?.tag}
            </p>
          </div>
          {!["raw", "training", "visual", "library"].includes(tab) && (
            <button onClick={save} disabled={!experiment}>
              保存比较
            </button>
          )}
        </div>
        {experiment?.sampling_warnings?.length > 0 &&
          !["raw", "training", "library", "visual"].includes(tab) && (
            <div className="sampling-warning" role="alert">
              <strong>错误的抽样分布结果</strong>
              <p>
                这组历史 mock 使用 uniform 星等抽样，偏离 power(3)
                后截取指定星等范围的约定。曲线、测光与 mock
                图保留用于追溯；请使用修正后的 power
                测试集进行正式比较。此标记不针对未注入的 full-field 图像。
              </p>
            </div>
          )}
        {experiment && experiment.kind !== "sam" &&
          !["raw", "training", "library", "visual"].includes(tab) && (
            <div className="identity-grid">
              <div>
                <span>01 / DATASET</span>
                <strong>
                  {experiment.bands?.join(" · ")} ·{" "}
                  {experiment.image_shape_yx?.join(" × ")}
                </strong>
                <small>
                  {experiment.dataset?.identity_verified
                    ? "pack SHA256 " + experiment.dataset.id.slice(0, 16)
                    : "历史数据身份待核验 · 不自动跨实验合并"}
                </small>
              </div>
              <div>
                <span>02 / EVALUATION</span>
                <strong>
                  {data.curves?.evaluation_groups?.toLocaleString() || "—"}{" "}
                  groups · K={k}
                </strong>
                <small>
                  {data.curves?.truth_sources?.toLocaleString() || "—"} injected
                  sources · frozen statistics
                </small>
              </div>
            </div>
          )}
        {experiment?.kind !== "sam" && !["raw", "training"].includes(tab) && (
          <nav aria-label="模型比较视图">
            {[
              ["library", "模型结果库"],
              ["results", "曲线与测光"],
              ["images", "Mock 图像"],
              ["fullfield", "Full-field FITS"],
              ["visual", "分组 visual"],
              ["provenance", "配置与 Runs"],
            ].map(([key, label]) => (
              <button
                className={tab === key ? "selected" : ""}
                key={key}
                onClick={() => setTab(key)}
              >
                {label}
              </button>
            ))}
          </nav>
        )}
        {tab === "library" &&
          (registry.data ? (
            <RegistryLibrary
              data={registryPresentation}
              modelId={registryModel}
              setModelId={(model: string, step?: number) => {
                setModelFilters({});
                selectModel(model, step);
              }}
              filters={modelFilters}
              focusStep={focusStep}
              reportRoute={reportRoute}
              setReportRoute={setReportRoute}
              comparisons={comparisons}
              changed={registry.refresh}
              editComparison={(doc: any) => setEditingComparison({ doc })}
              openComparison={openComparison}
              open={(items: any[]) => {
                setFacets(items);
                setId(items[0].id);
                setTab("results");
              }}
            />
          ) : (
            <p>{registry.error || "结果库尚未启用，可从历史入口浏览。"}</p>
          ))}
        {facets.length > 1 && !["library", "raw", "training"].includes(tab) && (
          <section className="control-card">
            <label>
              测试分面{" "}
              <select
                aria-label="Comparison facet"
                value={id}
                onChange={(e) => setId(e.target.value)}
              >
                {facets.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.tag}
                  </option>
                ))}
              </select>
            </label>
          </section>
        )}
        {tab === "images" &&
          experiment?.registry_missing_images?.length > 0 && (
            <p className="notice">
              以下结果尚无可交互小图：
              {experiment.registry_missing_images.join(" / ")}
              。曲线仍为完整评测。
            </p>
          )}
        {experiment && ["results", "images"].includes(tab) && (
          <section className="control-card">
            <div className="row">
              {experiment.photometry_policies && (
                <label>
                  测光方式{" "}
                  <select
                    aria-label="测光 policy"
                    value={photometryPolicy}
                    onChange={(e) =>
                      setPolicyChoice({
                        experiment: experiment.id,
                        policy: e.target.value,
                      })
                    }
                  >
                    {Object.entries(experiment.photometry_policies).map(
                      ([value, spec]: any) => (
                        <option key={value} value={value}>
                          {spec.label}
                        </option>
                      ),
                    )}
                  </select>
                </label>
              )}
              {experiment.photometry_policies && (
                <span className="muted">
                  测光方式切换不改变 Completeness、Purity 和 F1。
                </span>
              )}
              {experiment.kind !== "sam" && <label>
                K{" "}
                <select
                  aria-label="Prefix K"
                  value={k}
                  onChange={(e) => setK(+e.target.value)}
                >
                  {experiment.ks?.map((v: number) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>}
              {experiment.kind !== "sam" && <label>
                Band{" "}
                <select value={band} onChange={(e) => setBand(e.target.value)}>
                  {Object.keys(experiment.statistics || { all: {} }).map(
                    (v) => (
                      <option key={v}>{v}</option>
                    ),
                  )}
                </select>
              </label>}
              {tab === "images" && (
                <label>
                  {experiment.kind === "sam" ? "波段" : "Preview group"}{" "}
                  <select
                    aria-label="Preview group"
                    value={group}
                    onChange={(e) => setGroup(e.target.value)}
                  >
                    {experiment.groups?.map((v: number) => (
                      <option key={v}>{v}</option>
                    ))}
                  </select>
                </label>
              )}
              {experiment.kind !== "sam" && <span className="muted">图像组切换不改变全量统计</span>}
            </div>
            {tab === "images" && samComparison ? <div className="sam-run-controls" aria-label="SAM run 选择">
              <div className="row">
                <label>查看模式{" "}<select aria-label="查看模式" value={samMode} onChange={e => setSamMode(e.target.value)}>
                  <option value="compare">多 run 对比</option>
                  <option value="single">单 run</option>
                </select></label>
                {samChoices.inputs.length > 1 && <label>输入{" "}<select aria-label="输入" value={samSelection.activeInput}
                  onChange={e => setSamInput(e.target.value)}>
                  {samChoices.inputs.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select></label>}
                {samMode === "compare" && <button onClick={() => setSamHidden([])}>显示全部 run</button>}
              </div>
              {samMode === "compare" ? <div className="arm-list">
                {samChoices.runs.filter(([key]) => samSelection.available.has(key)).map(([key, label]) => (
                  <label key={key}><input type="checkbox" checked={!samHidden.includes(key)}
                    onChange={() => toggle(samHidden, key, setSamHidden)} />{label}</label>
                ))}
              </div> : <label>选择 run{" "}<select aria-label="选择 run" value={samSelection.activeFocus}
                onChange={e => setSamFocus(e.target.value)}>
                {samChoices.runs.filter(([key]) => samSelection.available.has(key)).map(([key, label]) =>
                  <option key={key} value={key}>{label}</option>)}
              </select></label>}
            </div> : <div className="arm-list">
              {Object.entries(experiment.models || {}).map(
                ([key, label]: any, i) => (
                  <label
                    key={key}
                    style={{ color: experiment.arm_colors?.[key] || color(i) }}
                  >
                    <input
                      type="checkbox"
                      checked={arms.includes(key)}
                      onChange={() => toggle(arms, key, setArms)}
                    />
                    {label}
                  </label>
                ),
              )}
            </div>}
          </section>
        )}
        {tab === "results" && experiment && (
          <>
            {!data.curves && (
              <section className="empty">
                此历史条目没有标准曲线导出。
                <a href={experiment.legacy_url}>打开兼容页面</a>
              </section>
            )}
            {data.curves && (
              <>
                <div className="row plot-controls">
                  <label>
                    <input
                      type="checkbox"
                      aria-label="50% reference"
                      checked={showHalf}
                      onChange={(e) => setShowHalf(e.target.checked)}
                    />
                    50% 参考线 / 交点
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={depth}
                      onChange={(e) => setDepth(e.target.checked)}
                    />
                    coadd 3σ
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={plus}
                      onChange={(e) => setPlus(e.target.checked)}
                    />
                    3σ + 1 mag
                  </label>
                  <label>
                    mag{" "}
                    <input
                      type="number"
                      step=".25"
                      value={range[0]}
                      onChange={(e) => {
                        const v = +e.target.value;
                        if (v < range[1]) setRange([v, range[1]]);
                      }}
                    />
                    —
                    <input
                      type="number"
                      step=".25"
                      value={range[1]}
                      onChange={(e) => {
                        const v = +e.target.value;
                        if (v > range[0]) setRange([range[0], v]);
                      }}
                    />
                  </label>
                  <small>
                    3σ 线跟随 coadd；90% 读自原始 summary；50%
                    为完整曲线首次下降交点的线性插值，无交点显示 —。
                  </small>
                </div>
                <div className="curve-grid">
                  {curveMetrics.map(({ field: metric, title, high, half }) => (
                    <MetricChart
                      key={metric}
                      title={title}
                      high={high}
                      half={half}
                      k={k}
                      series={selectedSeries("curves", high)}
                      metric={metric}
                      depths={references}
                      showDepth={depth}
                      showHalf={showHalf}
                      plusOne={plus}
                      range={range}
                    />
                  ))}
                </div>
                <div className="auxiliary-grid">
                  <CountPlot series={selectedSeries("curves")} range={range} />
                  <ExpandableChart
                    title={
                      experiment.photometry_policies
                        ? "Forced aperture photometry · " +
                          (photometryPolicy.endsWith("paired")
                            ? "(F_after − F_before − GT) / GT"
                            : "(F_after − GT) / GT")
                        : "Forced aperture photometry"
                    }
                    metric="photometry"
                    legend={
                      <ChartLegend series={selectedSeries("forced_boxplots")} />
                    }
                  >
                    {(enlarged) => (
                      <>
                        <div className="row auxiliary-controls">
                          <label>
                            <input
                              type="checkbox"
                              aria-label="Side by side photometry"
                              checked={side}
                              onChange={(e) => setSide(e.target.checked)}
                            />
                            同一 bin 并排
                          </label>
                          <label>
                            ΔF/F{" "}
                            <input
                              type="number"
                              step=".25"
                              aria-label="Photometry minimum"
                              value={boxRange[0]}
                              onChange={(e) => {
                                if (+e.target.value < boxRange[1])
                                  setBoxRange([+e.target.value, boxRange[1]]);
                              }}
                            />
                            —
                            <input
                              type="number"
                              step=".25"
                              aria-label="Photometry maximum"
                              value={boxRange[1]}
                              onChange={(e) => {
                                if (+e.target.value > boxRange[0])
                                  setBoxRange([boxRange[0], +e.target.value]);
                              }}
                            />
                          </label>
                        </div>
                        <ScientificPlot
                          series={selectedSeries("forced_boxplots")}
                          metric="photometry"
                          compact={!enlarged}
                          depths={references}
                          showDepth={depth}
                          plusOne={plus}
                          range={range}
                          boxRange={boxRange}
                          sideBySide={side}
                        />
                        <p className="muted">
                          所有注入源，包含未检出源。读取已有五数统计；悬停查看样本数和离群点计数。超出纵轴的箱线与离群点不显示。
                        </p>
                      </>
                    )}
                  </ExpandableChart>
                </div>
                <PairedPhotometryCharts
                  experiment={experiment}
                  policy={
                    experiment.photometry_policies
                      ? photometryPolicy
                      : undefined
                  }
                  k={k}
                  band={band}
                  arms={arms}
                  range={range}
                />
              </>
            )}
          </>
        )}
        {(["images", "fullfield"].includes(tab) ||
          (tab === "raw" && rawImages.length > 0)) && (
          <section className="control-card">
            <div className="row">
              <label>
                <input
                  type="checkbox"
                  checked={linked}
                  onChange={(e) => setLinked(e.target.checked)}
                />
                联动显示参数
              </label>
              <label title="同尺寸图像按原生像素坐标同步；不同尺寸保持独立，不进行 WCS 配准。">
                <input
                  type="checkbox"
                  checked={
                    tab === "raw" ? rawNavigationLinked : navigationLinked
                  }
                  onChange={(e) =>
                    (tab === "raw"
                      ? setRawNavigationLinked
                      : setNavigationLinked)(e.target.checked)
                  }
                />
                联动平移 / 缩放
              </label>
              {tab === "images" && experiment?.kind === "sam" && (
                <>
                  <label><input type="checkbox" checked={showTP} onChange={(e) => setShowTP(e.target.checked)} /> SAM 中心与椭圆</label>
                  <label><input type="checkbox" checked={showSeg} onChange={(e) => setShowSeg(e.target.checked)} /> Masks</label>
                  <label><input type="checkbox" checked={showConfidence} onChange={(e) => setShowConfidence(e.target.checked)} /> Confidence</label>
                </>
              )}
              {tab === "images" && experiment?.kind !== "sam" && (
                <>
                  <label>
                    <input
                      type="checkbox"
                      checked={showTruth}
                      onChange={(e) => setShowTruth(e.target.checked)}
                    />
                    GT 定位环
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={showFP}
                      onChange={(e) => setShowFP(e.target.checked)}
                    />
                    FP
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={showSeg}
                      onChange={(e) => setShowSeg(e.target.checked)}
                    />
                    Segmentation
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={showTP}
                      onChange={(e) => setShowTP(e.target.checked)}
                    />
                    TP
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={showExcluded}
                      onChange={(e) => setShowExcluded(e.target.checked)}
                    />
                    Excluded
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={showTruthImage}
                      onChange={(e) => setShowTruthImage(e.target.checked)}
                    />
                    Shared truth
                  </label>
                  <label>
                    Overlay mag{" "}
                    <input
                      type="number"
                      value={imageMagRange[0]}
                      onChange={(e) =>
                        setImageMagRange([+e.target.value, imageMagRange[1]])
                      }
                    />
                    –
                    <input
                      type="number"
                      value={imageMagRange[1]}
                      onChange={(e) =>
                        setImageMagRange([imageMagRange[0], +e.target.value])
                      }
                    />
                  </label>
                </>
              )}
            </div>
            {linked && (
              <>
                <label>
                  显示参考图{" "}
                  <select
                    aria-label="Display reference"
                    value={reference?.name || ""}
                    onChange={(e) => setDisplayReference(e.target.value)}
                  >
                    {displayCandidates.map((f) => (
                      <option key={f.name} value={f.name}>
                        {f.label}
                      </option>
                    ))}
                  </select>
                </label>
                <DisplayControls
                  value={display}
                  onChange={setDisplay}
                  effectiveLimits={
                    sharedLimits
                      ? [
                          display.low.trim() !== "" &&
                          Number.isFinite(+display.low)
                            ? +display.low
                            : sharedLimits[0],
                          display.high.trim() !== "" &&
                          Number.isFinite(+display.high)
                            ? +display.high
                            : sharedLimits[1],
                        ]
                      : undefined
                  }
                  adjustmentBounds={
                    referenceReport?.key === referenceKey
                      ? referenceReport.adjustmentBounds
                      : undefined
                  }
                  fullRangeLimits={
                    referenceReport?.key === referenceKey
                      ? referenceReport.bounds
                      : undefined
                  }
                />
                <small>
                  所有图像共用参考图的 ZScale 范围、Min/Max 和 stretch。
                </small>
              </>
            )}
          </section>
        )}
        {tab === "images" && (
          <>
            {experiment?.kind === "sam" ? (
              <>
                <SamConfig current={experiment.sam_config} />
                <p className="muted">青色为 SAM 检出中心与 proposal 椭圆（未匹配 GT）。点击中心查看分数和 mask 参数。FITS 原点在左下角。</p>
              </>
            ) : experiment?.kind === "injection" && experiment.groups_data?.[group]?.injection_counts ? (
              <InjectionCounts band={group} counts={experiment.groups_data[group].injection_counts} />
            ) : experiment?.kind === "injection" ? (
              <p className="muted">
                悬停或点击定位环，查看当前波段的逐源注入通量、AB 星等和 SNR。
                青色为主样本，紫色为近邻弱源，黄色为其余 Ignore。
              </p>
            ) : (
              <p className="muted">
                数值保持 evaluation FITS 坐标，显示时仅翻转一次 Y。沿用旧
                viewer：青色 GT 定位环 r={truth?.aperture_radius_pixels ?? 4.5}
                px，绿色 TP、红色 FP、灰色排除检出。悬停查看 GT / forced /
                detection 测光，点击固定详情；实际测光孔径以评测配置为准。
              </p>
            )}
            {samComparison && !samSelection.ids.length && <p className="muted">没有可见 run。请勾选至少一个，或点击「显示全部 run」。</p>}
            <div className={experiment?.kind === "sam" && Object.keys(visiblePanels).length === 1
              ? "image-grid sam-one-panel"
              : samComparison ? "image-grid sam-run-grid" : "image-grid"}
              style={samComparison && Object.keys(visiblePanels).length > 1
                ? { "--sam-columns": Object.keys(visiblePanels).length } as React.CSSProperties : undefined}>
              {showTruthImage &&
                truth?.image &&
                experiment?.groups_data?.[group]?.truth_image && (
                  <ImagePanel
                    title="Shared injected truth"
                    displayName="truth"
                    resource={experiment.groups_data[group].truth_image}
                    shape={truth.image.shape}
                    display={display}
                    linked={linked}
                    showTruth={showTruth}
                    magRange={imageMagRange}
                    overlay={{
                      truth: truth.truth,
                      aperture_radius_pixels: truth.aperture_radius_pixels,
                    }}
                  />
                )}
              {Object.entries(visiblePanels).map(([key, p]: any) => experiment?.kind === "sam" ? (
                <SamImagePanel key={`${experiment.id}:${group}:${key}`}
                  panel={p} label={experiment.models[p.model]}
                  title={experiment.title + " · " + group} band={group}
                  display={display} linked={linked}
                  showTP={showTP} showSeg={showSeg} showConfidence={showConfidence} />
              ) : (
                <ImagePanel
                  key={key}
                  displayName={p.model}
                  title={experiment.models[p.model] + " · K=" + k}
                  resource={p.image_resource}
                  segmentation={p.segmentation_resource}
                  segmentationAvailable={p.segmentation_available}
                  shape={p.image.shape}
                  showSeg={showSeg}
                  showTruth={showTruth}
                  showFP={showFP}
                  showTP={showTP}
                  showExcluded={showExcluded}
                  magRange={imageMagRange}
                  overlay={{
                    truth: truth?.truth,
                    catalogs: p.catalogs,
                    forced: p.forced,
                    aperture_radius_pixels:
                      p.aperture_radius_pixels ?? truth?.aperture_radius_pixels,
                  }}
                  display={display}
                  linked={linked}
                  requestInfo={p.counts}
                />
              ))}
            </div>
          </>
        )}
        {tab === "fullfield" && (
          <>
            <section className="control-card">
              <p>
                完整 FITS
                原地读取。全幅是训练天区诊断；不作为独立泛化结论。all168
                参考沿用原记录的输入池与预处理。
              </p>
              <div className="arm-list">
                {experiment?.fullfield?.map((f: any) => (
                  <label key={f.name}>
                    <input
                      type="checkbox"
                      checked={full.includes(f.name)}
                      onChange={() => toggle(full, f.name, setFull)}
                    />
                    {f.name}
                  </label>
                ))}
              </div>
              {!experiment?.fullfield?.length && (
                <p>此条目尚无登记的 full-field FITS；可从本地数据入口打开。</p>
              )}
            </section>
            <div className="image-grid">
              {experiment?.fullfield
                ?.filter((f: any) => full.includes(f.name))
                .map((f: any) => (
                  <ImagePanel
                    key={f.name}
                    displayName={f.name}
                    title={f.name}
                    resource={f.resource}
                    display={display}
                    linked={linked}
                  />
                ))}
            </div>
          </>
        )}
        {tab === "visual" && (
          <GroupedVisual
            entries={registry.data?.visuals || []}
            modelId={registryModel}
          />
        )}
        {tab === "provenance" && (
          <>
            <section className="chart-card">
              <h2>Scientific configuration / provenance</h2>
              <p>{experiment?.policy_label}</p>
              <p>
                相同资源按内容复用；路径映射与科学版本独立。展示方式不参与结果标识。
              </p>
              <details open>
                <summary>模型 / 数据 / 评测记录</summary>
                <pre>
                  {JSON.stringify(
                    {
                      dataset: experiment?.dataset,
                      models: experiment?.models,
                      policy: experiment?.model_policies,
                      provenance: experiment?.provenance_summary,
                      fullfield: experiment?.fullfield_provenance,
                    },
                    null,
                    2,
                  )}
                </pre>
              </details>
            </section>
            <section className="chart-card">
              <h2>Linked managed runs</h2>
              <select
                aria-label="Linked run"
                onChange={async (e) => {
                  try {
                    setRunInfo(
                      await api(
                        "/api/run?id=" + encodeURIComponent(e.target.value),
                      ),
                    );
                  } catch (err) {
                    setError(String(err));
                  }
                }}
              >
                <option value="">选择 run，读取状态和最新日志…</option>
                {runs.map((r) => (
                  <option key={r}>{r}</option>
                ))}
              </select>
              <pre>{JSON.stringify(runInfo, null, 2)}</pre>
            </section>
          </>
        )}
        {tab === "raw" && (
          <>
            <section className="chart-card">
              <div className="row">
                <label>
                  Registered root{" "}
                  <select
                    value={rawRoot}
                    onChange={(e) => {
                      setRawRoot(e.target.value);
                      setRawPath("");
                    }}
                  >
                    {catalog?.raw_roots.map((r: string) => (
                      <option key={r}>{r}</option>
                    ))}
                  </select>
                </label>
                <button
                  onClick={() =>
                    setRawPath(rawPath.split("/").slice(0, -1).join("/"))
                  }
                >
                  ↑ parent
                </button>
                <code>{rawPath || "/"}</code>
              </div>
              <p className="muted">
                FITS 支持多 HDU、3D plane、header 与 WCS 像素查询。HSC 的 TIFF
                pack 目前仅做目录概览；可在 Survey-prefix-FITS 查看已生成的 HSC
                FITS。
              </p>
              <div className="file-list">
                {rawList?.entries.map((e: any) => (
                  <button
                    key={e.relative}
                    disabled={!e.directory && !e.viewable}
                    onClick={async () => {
                      if (e.directory) {
                        setRawPath(e.relative);
                        return;
                      }
                      try {
                        setNotice("正在登记文件内容标识…");
                        const result = await api("/api/raw-open", {
                          root: rawRoot,
                          path: e.relative,
                        });
                        setRawImages((items) =>
                          [
                            ...items.filter(
                              (x) => x.resource !== result.resource,
                            ),
                            { name: e.name, ...result },
                          ].slice(-6),
                        );
                        setNotice("FITS 已打开；仅索引和按需图像区域被读取。");
                      } catch (err) {
                        setError(String(err));
                      }
                    }}
                  >
                    {e.directory ? "▸" : "▧"} {e.name}
                    <small>
                      {e.bytes
                        ? `${(e.bytes / 1024 / 1024).toFixed(1)} MB`
                        : ""}
                    </small>
                  </button>
                ))}
              </div>
              <small>
                {rawList?.entries.length} / {rawList?.total} entries ·
                每层最多展示 2000 项
              </small>
            </section>
            <div className="image-grid">
              {rawImages.map((f) => (
                <div key={f.resource}>
                  <button
                    onClick={() =>
                      setRawImages(rawImages.filter((x) => x !== f))
                    }
                  >
                    关闭 {f.name}
                  </button>
                  <ImagePanel
                    title={f.name}
                    displayName={f.name}
                    resource={f.resource}
                    display={display}
                    linked={linked}
                  />
                </div>
              ))}
            </div>
          </>
        )}
        {tab === "training" && <TrainingBrowser />}
        <footer>
          ASTRO VIEWER 0.2.0 · Read-only scientific artifacts · Byte Shuffle +
          Zstd · <a href={viewerUrl("/api/health")}>service status</a>
        </footer>
      </main>
    </ViewerProviders>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
