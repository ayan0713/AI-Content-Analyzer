import { useCallback, useEffect, useRef, useState } from "react";
import { getStats, listItems, updateItem } from "./api";
import { ItemCard } from "./components/ItemCard";
import { ACTION_LABELS, RELEVANCE_LABELS, VIEW_LABELS } from "./format";
import { ACTIONS, VIEWS } from "./types";
import type { Filters, Item, ItemPatch, Stats, View } from "./types";

const INITIAL: Filters = { view: "inbox", q: "", action: "", minRelevance: null };

/** Whether an item still belongs in a view after a change (mirrors the API's view filter). */
export function belongsTo(view: View, item: Item, now: Date = new Date()): boolean {
  const snoozeOver = item.snoozed_until !== null && new Date(item.snoozed_until) <= now;
  switch (view) {
    case "all":
      return true;
    case "inbox":
      return item.triage_status === "inbox" || (item.triage_status === "snoozed" && snoozeOver);
    case "snoozed":
      return item.triage_status === "snoozed" && !snoozeOver;
    default:
      return item.triage_status === view;
  }
}

interface Toast {
  text: string;
  undo?: () => void;
}

export function App() {
  const [filters, setFilters] = useState<Filters>(INITIAL);
  const [search, setSearch] = useState("");
  const [items, setItems] = useState<Item[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [toast, setToast] = useState<Toast | null>(null);
  const requestId = useRef(0);

  // Debounce typing into the search box.
  useEffect(() => {
    const t = setTimeout(() => setFilters((f) => (f.q === search ? f : { ...f, q: search })), 300);
    return () => clearTimeout(t);
  }, [search]);

  const refreshStats = useCallback(() => {
    getStats().then(setStats, () => setStats(null));
  }, []);

  const load = useCallback(async (f: Filters, offset: number) => {
    const id = ++requestId.current;
    setLoading(true);
    setError(null);
    try {
      const page = await listItems(f, offset);
      if (id !== requestId.current) return;
      setItems((prev) => (offset === 0 ? page.items : [...prev, ...page.items]));
      setTotal(page.total);
    } catch (e) {
      if (id === requestId.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(filters, 0);
  }, [filters, load]);

  useEffect(refreshStats, [refreshStats]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 6000);
    return () => clearTimeout(t);
  }, [toast]);

  const onPatch = useCallback(
    async (before: Item, patch: ItemPatch) => {
      let after: Item;
      try {
        after = await updateItem(before.id, patch);
      } catch (e) {
        setToast({ text: `Could not save: ${e instanceof Error ? e.message : String(e)}` });
        return;
      }
      if (belongsTo(filters.view, after)) {
        setItems((prev) => prev.map((i) => (i.id === after.id ? after : i)));
      } else {
        setItems((prev) => prev.filter((i) => i.id !== after.id));
        setTotal((n) => Math.max(0, n - 1));
      }
      if (patch.triage_status && patch.triage_status !== before.triage_status) {
        refreshStats();
        const undoPatch: ItemPatch = { triage_status: before.triage_status };
        if (before.triage_status === "snoozed") undoPatch.snoozed_until = before.snoozed_until;
        setToast({
          text: `Moved to ${VIEW_LABELS[patch.triage_status]}`,
          undo: () => {
            setToast(null);
            updateItem(before.id, undoPatch).then(
              () => {
                refreshStats();
                void load(filters, 0);
              },
              (e: unknown) => setToast({ text: `Undo failed: ${e instanceof Error ? e.message : String(e)}` }),
            );
          },
        });
      }
    },
    [filters, load, refreshStats],
  );

  const inboxCount = stats ? (stats.triage.inbox ?? 0) : null;

  return (
    <div className="app">
      <header className="top">
        <h1>Saves</h1>
        {stats && (
          <p className="meta" aria-live="polite">
            {inboxCount} in inbox · AI spend today ${Number(stats.llm_spent_today_usd).toFixed(2)}
          </p>
        )}
      </header>

      <nav className="tabs" aria-label="Views">
        {VIEWS.map((v) => (
          <button
            key={v}
            type="button"
            className={v === filters.view ? "tab active" : "tab"}
            aria-current={v === filters.view ? "page" : undefined}
            onClick={() => setFilters((f) => ({ ...f, view: v }))}
          >
            {VIEW_LABELS[v]}
            {stats && v !== "all" && v !== "inbox" && stats.triage[v] ? ` (${stats.triage[v]})` : ""}
          </button>
        ))}
      </nav>

      <div className="filters" role="search">
        <label>
          <span className="sr-only">Search</span>
          <input type="search" placeholder="Search captions and summaries" value={search} onChange={(e) => setSearch(e.target.value)} />
        </label>
        <label>
          <span className="sr-only">Suggested action</span>
          <select
            value={filters.action}
            onChange={(e) => setFilters((f) => ({ ...f, action: e.target.value as Filters["action"] }))}
          >
            <option value="">Any action</option>
            {ACTIONS.map((a) => (
              <option key={a} value={a}>
                {ACTION_LABELS[a]}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="sr-only">Minimum relevance</span>
          <select
            value={filters.minRelevance ?? ""}
            onChange={(e) =>
              setFilters((f) => ({ ...f, minRelevance: e.target.value === "" ? null : Number(e.target.value) }))
            }
          >
            <option value="">Any relevance</option>
            {[3, 2, 1].map((r) => (
              <option key={r} value={r}>
                {RELEVANCE_LABELS[r]}
                {r < 3 ? " or higher" : ""}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && (
        <div className="error" role="alert">
          Could not load saves: {error}.{" "}
          <button type="button" className="link-button" onClick={() => void load(filters, 0)}>
            Try again
          </button>
        </div>
      )}

      <p className="meta count">
        {loading && items.length === 0 ? "Loading…" : `${total} ${total === 1 ? "save" : "saves"}`}
      </p>

      {!loading && !error && items.length === 0 && (
        <p className="empty">{filters.view === "inbox" ? "Inbox zero. Nothing waiting." : "Nothing here."}</p>
      )}

      <div className="list">
        {items.map((item) => (
          <ItemCard key={item.id} item={item} onPatch={onPatch} />
        ))}
      </div>

      {items.length < total && (
        <button type="button" className="more" disabled={loading} onClick={() => void load(filters, items.length)}>
          {loading ? "Loading…" : "Load more"}
        </button>
      )}

      {toast && (
        <div className="toast" role="status">
          {toast.text}
          {toast.undo && (
            <button type="button" className="link-button" onClick={toast.undo}>
              Undo
            </button>
          )}
        </div>
      )}
    </div>
  );
}
