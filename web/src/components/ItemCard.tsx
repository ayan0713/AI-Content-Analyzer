import { useState } from "react";
import {
  ACTION_LABELS,
  SNOOZE_PRESETS,
  bodyText,
  deadlineLabel,
  formatDate,
  platformLabel,
  relevanceLabel,
  snoozeUntil,
} from "../format";
import type { Item, ItemPatch, TriageStatus } from "../types";

interface Props {
  item: Item;
  onPatch: (item: Item, patch: ItemPatch) => Promise<void>;
}

const STATUS_BUTTONS: { status: TriageStatus; label: string }[] = [
  { status: "kept", label: "Keep" },
  { status: "acted_on", label: "Done" },
  { status: "dismissed", label: "Dismiss" },
];

export function ItemCard({ item, onPatch }: Props) {
  const [busy, setBusy] = useState(false);
  const [editingNote, setEditingNote] = useState(false);
  const [note, setNote] = useState(item.user_note ?? "");
  const [editingDeadline, setEditingDeadline] = useState(false);
  const [deadline, setDeadline] = useState(item.expires_on ?? "");
  const [showCaption, setShowCaption] = useState(false);

  const deadlineInfo = deadlineLabel(item.expires_on);
  const who = item.author_username ? `@${item.author_username}` : (item.author_name ?? "Unknown creator");
  const status = item.triage_status;

  async function patch(p: ItemPatch) {
    setBusy(true);
    try {
      await onPatch(item, p);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="card" aria-labelledby={`item-${item.id}-who`} aria-busy={busy}>
      <header className="card-head">
        <div className="who">
          <span id={`item-${item.id}-who`} className="author">
            {who}
          </span>
          <span className="meta">
            {platformLabel(item)}
            {item.last_saved_at ? ` · saved ${formatDate(item.last_saved_at)}` : ""}
          </span>
        </div>
        <div className="chips">
          <span className={`chip rel-${item.relevance ?? "na"}`} title="Relevance to your goals">
            {relevanceLabel(item.relevance)}
          </span>
          {item.suggested_action && item.suggested_action !== "none" && (
            <span className="chip action">{ACTION_LABELS[item.suggested_action]}</span>
          )}
          {deadlineInfo && (
            <span className={`chip tone-${deadlineInfo.tone}`} title={deadlineTitle(item)}>
              {deadlineInfo.text}
            </span>
          )}
          {item.content_availability === "lure" && (
            <span className="chip muted" title="The post asks you to comment to get the real content by DM">
              Comment-for-DM
            </span>
          )}
        </div>
      </header>

      <p className="body">{bodyText(item)}</p>
      {item.summary && item.caption && (
        <button type="button" className="link-button" onClick={() => setShowCaption((v) => !v)}>
          {showCaption ? "Hide original caption" : "Show original caption"}
        </button>
      )}
      {showCaption && <p className="caption">{item.caption}</p>}

      {item.topics.length > 0 && (
        <ul className="topics" aria-label="Topics">
          {item.topics.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      )}

      {item.user_note && !editingNote && <p className="note">Note: {item.user_note}</p>}
      {status === "snoozed" && item.snoozed_until && (
        <p className="meta">Snoozed until {formatDate(item.snoozed_until)}</p>
      )}

      {editingNote && (
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            void patch({ user_note: note }).then(() => setEditingNote(false));
          }}
        >
          <label htmlFor={`note-${item.id}`} className="sr-only">
            Note
          </label>
          <textarea id={`note-${item.id}`} value={note} rows={2} onChange={(e) => setNote(e.target.value)} />
          <button type="submit" disabled={busy}>
            Save note
          </button>
          <button type="button" className="quiet" onClick={() => setEditingNote(false)}>
            Cancel
          </button>
        </form>
      )}

      {editingDeadline && (
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            void patch({ expires_on: deadline || null }).then(() => setEditingDeadline(false));
          }}
        >
          <label htmlFor={`deadline-${item.id}`}>Deadline</label>
          <input id={`deadline-${item.id}`} type="date" value={deadline} onChange={(e) => setDeadline(e.target.value)} />
          <button type="submit" disabled={busy}>
            Save deadline
          </button>
          {item.expires_on && (
            <button type="button" className="quiet" onClick={() => void patch({ expires_on: null }).then(() => setEditingDeadline(false))}>
              Clear
            </button>
          )}
          <button type="button" className="quiet" onClick={() => setEditingDeadline(false)}>
            Cancel
          </button>
        </form>
      )}

      <footer className="actions">
        <a href={item.canonical_url} target="_blank" rel="noopener noreferrer" className="open">
          Open
        </a>
        {status !== "inbox" && (
          <button type="button" disabled={busy} onClick={() => void patch({ triage_status: "inbox" })}>
            Back to inbox
          </button>
        )}
        {STATUS_BUTTONS.filter((b) => b.status !== status).map((b) => (
          <button key={b.status} type="button" disabled={busy} onClick={() => void patch({ triage_status: b.status })}>
            {b.label}
          </button>
        ))}
        <label className="sr-only" htmlFor={`snooze-${item.id}`}>
          Snooze
        </label>
        <select
          id={`snooze-${item.id}`}
          value=""
          disabled={busy}
          onChange={(e) => {
            const days = Number(e.target.value);
            if (days > 0) void patch({ triage_status: "snoozed", snoozed_until: snoozeUntil(days) });
          }}
        >
          <option value="">Snooze…</option>
          {SNOOZE_PRESETS.map((p) => (
            <option key={p.days} value={p.days}>
              {p.label}
            </option>
          ))}
        </select>
        <button type="button" className="quiet" onClick={() => setEditingNote((v) => !v)}>
          {item.user_note ? "Edit note" : "Add note"}
        </button>
        <button type="button" className="quiet" onClick={() => setEditingDeadline((v) => !v)}>
          {item.expires_on ? "Change deadline" : "Set deadline"}
        </button>
      </footer>
    </article>
  );
}

function deadlineTitle(item: Item): string {
  if (item.expires_on_source === "user") return "Deadline you set";
  return item.expires_on_confidence ? `Deadline guessed by AI (${item.expires_on_confidence} confidence)` : "Deadline";
}
