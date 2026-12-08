import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "./transport";
import {
  NAVIGATION_KEY,
  readNavigation,
  touchModels,
  orderedModels,
  SORT_KEY,
  VISIT_KEY,
  SORT_MODES,
  collapsedTagCount,
  matchesModelFilters,
  modelSubtitle,
  trainingTypes,
  toggleModelFilter,
} from "./model-navigation";

import { ModelFilters, TrainingLinks } from "./ModelIdentity";

export function useModelNavigation() {
  const [sortMode, setSortMode] = useState(() => {
    try {
      const mode = localStorage.getItem(SORT_KEY);
      return mode && mode in SORT_MODES ? mode : "recent";
    } catch {
      return "recent";
    }
  });
  const lastVisit = useRef<string | null>(null);
  if (lastVisit.current === null) {
    try {
      lastVisit.current = sessionStorage.getItem(VISIT_KEY) || "";
    } catch {
      lastVisit.current = "";
    }
  }
  const [preferences, setPreferences] = useState<any>(() => {
    try {
      return readNavigation(localStorage);
    } catch {
      return {};
    }
  });
  function update(fn: (old: any) => any) {
    setPreferences((old: any) => {
      const next = fn(old);
      try {
        localStorage.setItem(NAVIGATION_KEY, JSON.stringify(next));
      } catch {
        /* session-only */
      }
      return next;
    });
  }
  useEffect(() => {
    const changed = (e: StorageEvent) => {
      if (e.key === NAVIGATION_KEY || e.key === null)
        setPreferences(readNavigation(localStorage));
      if (e.key === SORT_KEY || e.key === null) {
        const mode = localStorage.getItem(SORT_KEY);
        setSortMode(mode && mode in SORT_MODES ? mode : "recent");
      }
    };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, []);
  return {
    preferences,
    sortMode,
    sort: (mode: string) => {
      if (!(mode in SORT_MODES)) return;
      setSortMode(mode);
      try {
        localStorage.setItem(SORT_KEY, mode);
      } catch {
        /* session-only */
      }
    },
    visit: (context: string, ids: string[]) => {
      if (lastVisit.current === context) return;
      lastVisit.current = context;
      try {
        sessionStorage.setItem(VISIT_KEY, context);
      } catch {
        /* page-only deduplication */
      }
      if (ids.length) update((p) => touchModels(p, ids));
    },
    pin: (id: string) =>
      update((p) => ({ ...p, [id]: { ...p[id], pinned: !p[id]?.pinned } })),
  };
}

function ModelTags({ model, filter, setFilter }: any) {
  const [expanded, setExpanded] = useState(false);
  const [count, setCount] = useState(3);
  const measure = useRef<HTMLDivElement>(null);
  const tags = [
    ...model.customTags.map((label: string) => ({
      label,
      kind: "custom",
      source: "人工标签",
    })),
    ...model.configTags,
    ...(model.tags || [])
      .filter(
        (label: string) =>
          !model.customTags.includes(label) &&
          !model.configTags.some((t: any) => t.label === label),
      )
      .map((label: string) => ({ label, kind: "config", source: "登记标签" })),
  ];
  const unique = tags.filter(
    (t, i) => tags.findIndex((v) => v.label === t.label) === i,
  );
  const key = unique.map((t) => t.label).join("\0");
  useLayoutEffect(() => {
    const node = measure.current;
    if (!node) return;
    const resize = () => {
      const widths = [...node.children].map(
        (e) => e.getBoundingClientRect().width,
      );
      setCount(
        collapsedTagCount(widths.slice(0, -1), node.clientWidth, widths.at(-1)),
      );
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(node);
    return () => observer.disconnect();
  }, [key]);
  return (
    <div className="model-tag-area">
      <div ref={measure} className="model-tags tag-measure" aria-hidden="true">
        {unique.map((t) => (
          <span className="tag-chip" key={t.label}>
            {t.label}
          </span>
        ))}
        <span className="tag-chip">+{unique.length}</span>
      </div>
      <div className="model-tags visible-tags">
        {(expanded ? unique : unique.slice(0, count)).map((t) => (
          <button
            key={t.label}
            className={`tag-chip ${t.kind === "custom" ? "custom-tag" : "config-tag"} ${filter === t.label ? "selected" : ""}`}
            data-tag-kind={t.kind}
            data-distinguishing={t.distinguishing || false}
            title={`${t.source}${t.distinguishing ? " · 同类实验的区别属性" : ""}；点击筛选`}
            onClick={() => setFilter(filter === t.label ? "" : t.label)}
          >
            {t.label}
          </button>
        ))}
        {count < unique.length && (
          <button
            className="tag-chip tag-more"
            aria-label={
              expanded
                ? "收起训练标签"
                : `展开其余 ${unique.length - count} 个标签`
            }
            aria-expanded={expanded}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? "收起" : `+${unique.length - count}`}
          </button>
        )}
      </div>
    </div>
  );
}

function TagEditor({ model, saved, close }: any) {
  const [expected] = useState<string[]>(model.customTags);
  const [tags, setTags] = useState<string[]>(model.customTags);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const additions = () => [
    ...new Set([
      ...tags,
      ...draft
        .split(/[,，\n]/)
        .map((s) => s.trim())
        .filter(Boolean),
    ]),
  ];
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const result = await api("/api/registry/model-tags", {
        id: model.id,
        tags: additions(),
        expected,
      });
      saved(model.id, result.tags);
      close();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="model-tag-editor"
      onSubmit={submit}
      aria-label={`编辑标签 ${model.label}`}
    >
      <div className="model-tags">
        {tags.map((tag) => (
          <button
            type="button"
            className="tag-chip"
            key={tag}
            aria-label={`删除标签 ${tag}`}
            disabled={busy}
            onClick={() => setTags(tags.filter((t) => t !== tag))}
          >
            {tag} ×
          </button>
        ))}
      </div>
      <label>
        实验标签
        <input
          autoFocus
          aria-label="新标签"
          value={draft}
          maxLength={980}
          disabled={busy}
          placeholder="如：红端、基座、待比较"
          onChange={(e) => setDraft(e.target.value)}
        />
      </label>
      <small>逗号分隔；标签保存在服务器。</small>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="row">
        <button disabled={busy} type="submit">
          {busy ? "保存中…" : "保存标签"}
        </button>
        <button type="button" disabled={busy} onClick={close}>
          取消
        </button>
      </div>
    </form>
  );
}

export function ModelSidebar({
  models,
  navigation,
  selected,
  active,
  select,
  savedTags,
  filters = {},
  changeFilters,
}: any) {
  const [query, setQuery] = useState("");
  const [tag, setTag] = useState("");
  const [editing, setEditing] = useState("");
  const visible = orderedModels(
    models.filter((m: any) => m.verified && matchesModelFilters(m, filters)),
    navigation.preferences,
    query,
    tag,
    navigation.sortMode,
  );
  const allTags = [
    ...new Set(
      models.filter((m: any) => m.verified).flatMap((m: any) => m.tags),
    ),
  ] as string[];
  // Retain a selected tag even if it was removed in another window, allowing an explicit clear.
  if (tag && !allTags.includes(tag)) allTags.push(tag);
  return (
    <div className="model-browser">
      <ModelFilters
        models={models.filter((m: any) => m.verified)}
        filters={filters}
        change={changeFilters}
      />
      <div className="model-filters">
        <input
          className="search"
          aria-label="搜索模型"
          type="search"
          placeholder="搜索模型 / 标签 / 日期…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="row">
          <select
            aria-label="模型排序"
            value={navigation.sortMode}
            onChange={(e) => navigation.sort(e.target.value)}
          >
            {Object.entries(SORT_MODES).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <small>{visible.length} 个模型</small>
        </div>
        <div className="row tag-filter-row">
          <select
            aria-label="筛选实验标签"
            value={tag}
            onChange={(e) => setTag(e.target.value)}
          >
            <option value="">全部标签</option>
            {allTags.sort().map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </div>
      </div>
      <div className="library model-list" aria-label="模型列表">
        {!visible.length && (
          <p className="muted">
            没有匹配的模型。
            <button
              onClick={() => {
                setQuery("");
                setTag("");
                changeFilters({});
              }}
            >
              清除筛选
            </button>
          </p>
        )}
        {visible.map((m: any, i: number) => {
          const pinned = !!navigation.preferences[m.id]?.pinned;
          const heading =
            i === 0 ||
            pinned !== !!navigation.preferences[visible[i - 1].id]?.pinned;
          return (
            <React.Fragment key={m.id}>
              {heading && (
                <div className="model-section-label">
                  {pinned
                    ? "已置顶"
                    : SORT_MODES[
                        navigation.sortMode as keyof typeof SORT_MODES
                      ]}
                </div>
              )}
              <article
                className={`model-row ${selected === m.id && active ? "active" : ""}`}
                data-model-id={m.id}
                data-pinned={pinned}
              >
                <div className="model-row-heading">
                  <button
                    className="experiment model-select"
                    onClick={() => select(m.id)}
                    aria-current={
                      selected === m.id && active ? "true" : undefined
                    }
                  >
                    <span className="model-name" title={m.originalLabel}>
                      #{m.model_no || m.added_seq} · {m.title}
                    </span>
                  </button>
                  <button
                    className={`model-pin ${pinned ? "pinned" : ""}`}
                    aria-label={`${pinned ? "取消置顶" : "置顶"} ${m.title}`}
                    aria-pressed={pinned}
                    title={pinned ? "取消置顶" : "置顶"}
                    onClick={() => navigation.pin(m.id)}
                  >
                    {pinned ? "★" : "☆"}
                  </button>
                </div>
                <div className="identity-filters">
                  <button
                    onClick={() =>
                      changeFilters(
                        toggleModelFilter(
                          filters,
                          "modelFamily",
                          m.modelFamily,
                        ),
                      )
                    }
                  >
                    {m.modelFamily}
                  </button>
                  <button
                    onClick={() =>
                      changeFilters(
                        toggleModelFilter(
                          filters,
                          "trainingDomain",
                          m.trainingDomain,
                        ),
                      )
                    }
                  >
                    {m.trainingDomain}
                  </button>
                  <button
                    onClick={() =>
                      changeFilters(
                        toggleModelFilter(
                          filters,
                          "training_type",
                          m.training_type || "unknown",
                        ),
                      )
                    }
                  >
                    {trainingTypes[m.training_type] || "类型未登记"}
                  </button>
                </div>
                <p className="model-subtitle">{modelSubtitle(m)}</p>
                {m.parent_model_no && (
                  <button
                    className="parent-link"
                    onClick={() => select(m.parent_model_id, m.parent_step)}
                  >
                    来源 #{m.parent_model_no} / step{m.parent_step}
                  </button>
                )}
                <details className="model-config-tags">
                  <summary>配置与标签 · {m.tags.length}</summary>
                  <ModelTags model={m} filter={tag} setFilter={setTag} />
                </details>
                <TrainingLinks model={m} compact />
                <div className="model-meta">
                  <small
                    className="model-date"
                    title="实验日期；不是添加日期或最后查看时间。"
                  >
                    {m.date || (m.id === "coadd" ? "共享基线" : "日期未登记")}
                  </small>
                  <small>{m.checkpointCount} 个已评测 checkpoint</small>
                  {navigation.sortMode === "frequent" && (
                    <small className="model-use-count">
                      使用 {navigation.preferences[m.id]?.useCount || 0} 次
                    </small>
                  )}
                  {navigation.sortMode === "added" && (
                    <small
                      className="model-addition"
                      title={
                        m.added_source === "legacy_registry_order"
                          ? "历史模型：按原结果库入库顺序迁移；不是训练日期"
                          : `首次添加 ${m.added_at || "未记录"}`
                      }
                    >
                      添加 #{m.added_seq || "—"}
                    </small>
                  )}
                </div>
                <div className="model-tag-actions">
                  <button
                    className="edit-tags"
                    aria-label={`编辑标签 ${m.label}`}
                    onClick={() => setEditing(editing === m.id ? "" : m.id)}
                  >
                    {m.customTags.length ? "编辑人工标签" : "+ 人工标签"}
                  </button>
                </div>
                {editing === m.id && (
                  <TagEditor
                    key={m.id}
                    model={m}
                    saved={savedTags}
                    close={() => setEditing("")}
                  />
                )}
              </article>
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
}
