import React, { useEffect, useState, useRef } from "react";
import { api } from "./transport";
import { color } from "./Plots";
import { modelSubtitle } from "./model-navigation";

export function useComparisons() {
  const [items, setItems] = useState<any[]>([]),
    [error, setError] = useState("");
  const refresh = async () => {
    try {
      setItems(await api("/api/comparisons"));
      setError("");
    } catch (e) {
      setError(String(e));
    }
  };
  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 20000);
    return () => clearInterval(timer);
  }, []);
  return { items, error, refresh };
}

export function SavedComparisons({
  items,
  open,
  edit,
  refresh,
  compact = false,
}: any) {
  const [scope, setScope] = useState("saved"),
    [query, setQuery] = useState(""),
    [error, setError] = useState("");
  const rows = items
    .filter((c: any) =>
      scope === "trash"
        ? c.archived
        : !c.archived && (scope === "history" ? !c.saved : c.saved),
    )
    .filter((c: any) =>
      (c.name + " " + (c.description || ""))
        .toLowerCase()
        .includes(query.toLowerCase()),
    )
    .sort((a: any, b: any) => Number(!!b.pinned) - Number(!!a.pinned));
  async function change(c: any, patch: any) {
    try {
      await api("/api/comparisons/save", {
        ...c,
        ...patch,
        expected_revision: c.revision || 0,
      });
      await refresh();
      setError("");
    } catch (e) {
      setError(String(e));
    }
  }
  return (
    <div className={`comparison-manager ${compact ? "compact" : ""}`}>
      <div className="row">
        <select
          aria-label={compact ? "侧栏比较范围" : "比较范围"}
          value={scope}
          onChange={(e) => setScope(e.target.value)}
        >
          <option value="saved">已保存</option>
          <option value="history">历史比较</option>
          <option value="trash">回收站</option>
        </select>
        <input
          aria-label={compact ? "搜索侧栏比较" : "搜索比较"}
          placeholder="搜索比较…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {!rows.length && <p className="muted">暂无匹配比较。</p>}
      {rows.map((c: any) => (
        <article key={c.id} className="saved-comparison">
          <button className="comparison-name" onClick={() => open(c)}>
            {c.pinned ? "★ " : ""}
            {c.name}
          </button>
          {!compact && (
            <p className="muted">
              {c.result_ids?.length || 0} 个结果 ·{" "}
              {c.follow_latest ? "跟随最新已评测" : "固定 checkpoint"}
              {c.description ? ` · ${c.description}` : ""}
            </p>
          )}
          <div className="row comparison-actions">
            <button onClick={() => edit(c)}>编辑</button>
            <button onClick={() => change(c, { pinned: !c.pinned })}>
              {c.pinned ? "取消置顶" : "置顶"}
            </button>
            <button onClick={() => change(c, { archived: !c.archived })}>
              {c.archived ? "恢复" : "删除"}
            </button>
          </div>
        </article>
      ))}
      {scope === "trash" && (
        <small>删除只影响比较记录，恢复后可继续使用。</small>
      )}
    </div>
  );
}

export function ComparisonEditor({
  document: doc,
  data,
  viewState,
  close,
  saved,
}: any) {
  const [name, setName] = useState(doc?.name || ""),
    [description, setDescription] = useState(doc?.description || "");
  const [ids, setIds] = useState<string[]>(doc?.result_ids || []),
    [settings, setSettings] = useState<any>(doc?.arm_settings || {});
  const [query, setQuery] = useState(""),
    [allow, setAllow] = useState(!!doc?.allow_profiles),
    [follow, setFollow] = useState(!!doc?.follow_latest);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const dialogRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
      if (e.key === "Tab") {
        const fields = Array.from(
          dialogRef.current?.querySelectorAll<HTMLElement>(
            'button:not(:disabled),input:not(:disabled),textarea,select,[tabindex="0"]',
          ) || [],
        ).filter((e) => e.getClientRects().length);
        const first = fields[0],
          last = fields[fields.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("keydown", key);
      document.body.style.overflow = overflow;
      before?.focus();
    };
  }, []);
  const models = Object.fromEntries(
    (data?.models || []).map((m: any) => [m.id, m]),
  );
  const results = Object.fromEntries(
    (data?.results || []).map((r: any) => [r.id, r]),
  );
  const cases = Object.fromEntries(
    (data?.test_cases || []).map((c: any) => [c.id, c]),
  );
  const label = (r: any) => {
    const m: any = models[r?.model_id];
    return r
      ? `#${m?.model_no || m?.added_seq || "?"} · ${m ? modelSubtitle(m) : r.label}${r.step != null ? ` · step${r.step}` : ""} · K=${r.k} · SEP ${r.evaluation_id?.slice(-6)}`
      : "历史结果（当前列表不可用）";
  };
  const matches = (data?.results || [])
    .filter(
      (r: any) =>
        !ids.includes(r.id) &&
        r.scope !== "preflight" &&
        query
          .toLowerCase()
          .split(/\s+/)
          .filter(Boolean)
          .every((w) =>
            (label(r) + " " + cases[r.case_id]?.label)
              .toLowerCase()
              .includes(w),
          ),
    )
    .slice(0, 30);
  const pref = (id: string, patch: any) =>
    setSettings((s: any) => ({ ...s, [id]: { ...s[id], ...patch } }));
  const move = (index: number, direction: number) =>
    setIds((old) => {
      const next = [...old],
        other = index + direction;
      if (other >= 0 && other < next.length)
        [next[index], next[other]] = [next[other], next[index]];
      return next;
    });
  async function save(copy = false) {
    setBusy(true);
    setError("");
    try {
      const value = await api("/api/comparisons/save", {
        ...(doc || {}),
        id: copy ? undefined : doc?.id,
        expected_revision: doc?.revision || 0,
        name,
        description,
        result_ids: ids,
        arm_settings: settings,
        view_state: viewState || doc?.view_state || {},
        allow_profiles: allow,
        follow_latest: follow,
        archived: false,
      });
      await saved(value);
      close();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="workspace-backdrop">
      <section
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="编辑比较"
        className="workspace-dialog"
      >
        <div className="row">
          <h2>{doc?.id ? "编辑比较" : "保存比较"}</h2>
          <button onClick={close} aria-label="关闭比较编辑">
            关闭 ×
          </button>
        </div>
        <label>
          名称
          <input
            autoFocus
            aria-label="比较名称"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={120}
          />
        </label>
        <label>
          备注
          <textarea
            aria-label="比较备注"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        <div className="row">
          <label>
            <input
              type="checkbox"
              checked={allow}
              onChange={(e) => setAllow(e.target.checked)}
            />
            叠加不同评测配置
          </label>
          <label>
            <input
              type="checkbox"
              checked={follow}
              onChange={(e) => setFollow(e.target.checked)}
            />
            跟随最新已评测 checkpoint
          </label>
        </div>
        <p className="muted">
          不同测试集自动分面；初始化基座 step 与当前微调 step
          独立。颜色和显示名随结果保存。
        </p>
        <div className="comparison-members">
          {ids.map((id, index) => (
            <article key={id}>
              <div className="row">
                <strong>{label(results[id])}</strong>
                <button
                  onClick={() => move(index, -1)}
                  disabled={!index}
                  aria-label={`上移结果 ${index + 1}`}
                >
                  ↑
                </button>
                <button
                  onClick={() => move(index, 1)}
                  disabled={index === ids.length - 1}
                  aria-label={`下移结果 ${index + 1}`}
                >
                  ↓
                </button>
                <button
                  onClick={() => setIds((old) => old.filter((x) => x !== id))}
                >
                  移除
                </button>
              </div>
              <small>{cases[results[id]?.case_id]?.label}</small>
              <div className="row">
                <input
                  aria-label={`结果 ${index + 1} 显示名称`}
                  placeholder="显示名称（可选）"
                  value={settings[id]?.label || ""}
                  onChange={(e) => pref(id, { label: e.target.value })}
                />
                <input
                  type="color"
                  aria-label={`结果 ${index + 1} 颜色`}
                  value={
                    settings[id]?.color ||
                    color(
                      (doc?.color_slots || doc?.result_ids || ids).indexOf(id) <
                        0
                        ? index
                        : (doc?.color_slots || doc?.result_ids || ids).indexOf(
                            id,
                          ),
                    )
                  }
                  onChange={(e) => pref(id, { color: e.target.value })}
                />
              </div>
            </article>
          ))}
        </div>
        {!doc?.legacy_id && (
          <details>
            <summary>
              添加 / 更换 checkpoint · 当前 {ids.length}/32 个结果
            </summary>
            <input
              aria-label="搜索待加入结果"
              placeholder="#编号 / step / 波段 / SEP…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <div className="result-picker">
              {matches.map((r: any) => (
                <button
                  disabled={ids.length >= 32}
                  key={r.id}
                  onClick={() => setIds((old) => [...old, r.id])}
                >
                  ＋ {label(r)}
                  <small>{cases[r.case_id]?.label}</small>
                </button>
              ))}
            </div>
          </details>
        )}
        {!!doc?.history?.length && (
          <details>
            <summary>修改历史 · {doc.history.length}</summary>
            {doc.history.map((h: any, i: number) => (
              <p key={i}>
                v{h.revision || 0} · {h.name} · {h.result_ids?.length || 0}{" "}
                个结果 · {h.updated_at || h.created_at}
              </p>
            ))}
          </details>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <div className="row editor-footer">
          <button disabled={busy || !name.trim()} onClick={() => save(false)}>
            保存
          </button>
          {doc?.id && (
            <button disabled={busy || !name.trim()} onClick={() => save(true)}>
              另存为新比较
            </button>
          )}
          <button onClick={close}>取消</button>
        </div>
      </section>
    </div>
  );
}
